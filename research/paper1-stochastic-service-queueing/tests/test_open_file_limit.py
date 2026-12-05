"""The harness raises its open-file soft limit and fails closed when it cannot (T9 on the CPU pod, 2026-11-22).

512 outstanding requests x about 4 descriptors each exceed a container's default soft limit of 1024;
estimate crashed with EMFILE in an overloaded capacity probe. The soft limit is raised within the hard
limit at the CLI entry point, and never lowered. Approved with additions (2026-11-22, Category A):
qualify, estimate and collect compute ``outstanding_cap (signed config) x 4 + 256`` and refuse with
OPEN_FILE_LIMIT_TOO_LOW when the soft limit after raising is lower; the (soft, hard) in effect is
recorded in every server start event. The gate itself writes nothing: a refused command leaves the
campaign unchanged (test_estimate_refuses_a_campaign_v4_with_final_runs).
"""

from __future__ import annotations

import argparse
import json
import resource
import subprocess
import sys
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from tests.v4_pilot_collect_fixtures import PILOT, seat_and_freeze


def test_the_soft_limit_is_raised_within_the_hard_limit() -> None:
    code = (
        "import resource\n"
        "soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)\n"
        "resource.setrlimit(resource.RLIMIT_NOFILE, (256, hard))\n"
        "from paper1 import nvidia_commands as c\n"
        "after = c.raise_open_file_limit(4096)\n"
        "want = 4096 if hard == resource.RLIM_INFINITY else min(4096, hard)\n"
        "assert after[0] == want and after[1] == hard, (after, hard)\n"
        "assert c.raise_open_file_limit(512)[0] == want  # never lowered\n"
        "print('ok')\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0 and "ok" in proc.stdout, proc.stderr[-2000:]


def test_the_cli_entry_point_raises_and_gates() -> None:
    import inspect

    src = inspect.getsource(cmds.campaign_main)
    assert "raise_open_file_limit()" in src and "_open_file_limit_gate(cmd, args, hooks)" in src
    # closing-check: the S6 closing capacity check, sample-size record 2026-12-04 §5
    assert cmds.OPEN_FILE_GATED_COMMANDS == {"qualify", "estimate", "collect", "closing-check"}
    assert cmds.required_open_files(512) == 2304


def test_a_hard_limit_below_the_requirement_refuses(tmp_path: Path) -> None:
    """A real process whose hard limit is 1024: raising cannot reach 2304, so estimate refuses
    before doing anything, with the T11 reason code and the numbers."""
    code = (
        "import resource, sys\n"
        "resource.setrlimit(resource.RLIMIT_NOFILE, (1024, 1024))\n"
        "from paper1 import nvidia_commands as c\n"
        f"rc = c.campaign_main(['estimate', '--campaign', {PILOT!r}, '--root', {str(tmp_path)!r},"
        f" '--authorization', {str(tmp_path / 'auth.json')!r}])\n"
        "sys.exit(rc)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 2, proc.stderr[-2000:]
    assert "estimate refused: OPEN_FILE_LIMIT_TOO_LOW" in proc.stderr
    assert "soft=1024 hard=1024 required=2304" in proc.stderr
    assert not (tmp_path / PILOT).exists()  # the gate never creates a campaign directory


@pytest.fixture(scope="module")
def frozen_pilot(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("fd-gate")
    seeded, campaign_dir, _toml, _runs, hooks, _trace = seat_and_freeze(tmp / "pilot")
    return seeded.root, campaign_dir, hooks


@pytest.mark.parametrize("cmd", ["qualify", "estimate", "collect"])
def test_each_gated_command_reads_the_signed_cap_and_writes_nothing(frozen_pilot, cmd, capsys) -> None:
    root, campaign_dir, hooks = frozen_pilot
    args = argparse.Namespace(campaign=PILOT, root=root)
    before = sorted(p.relative_to(campaign_dir) for p in campaign_dir.rglob("*"))

    low = {**hooks, "open_file_limit_probe": lambda: (1024, 1024)}
    assert cmds._open_file_limit_gate(cmd, args, low) == 2
    err = capsys.readouterr().err
    assert f"{cmd} refused: OPEN_FILE_LIMIT_TOO_LOW" in err
    # The cap comes from the signed campaign TOML's [limits], not from a literal.
    assert "soft=1024 hard=1024 required=2304 (outstanding_cap 512 from campaign_toml_limits" in err

    high = {**hooks, "open_file_limit_probe": lambda: (4096, 1048576)}
    assert cmds._open_file_limit_gate(cmd, args, high) is None
    assert sorted(p.relative_to(campaign_dir) for p in campaign_dir.rglob("*")) == before


def test_every_server_start_records_the_open_file_limits(tmp_path: Path, monkeypatch) -> None:
    from tests.test_nvidia_preflight_pass2d import _start

    _seen, logdir = _start(tmp_path, monkeypatch, {"startup_timeout_s": 600.0, "health_timeout_s": 600.0})
    event = [json.loads(x) for x in (logdir / "startup-events.jsonl").read_text().splitlines()][-1]
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    assert (event["open_files_soft"], event["open_files_hard"]) == (soft, hard)


def test_a_larger_runtime_config_cap_makes_the_check_stricter(frozen_pilot) -> None:
    root, _campaign_dir, hooks = frozen_pilot
    cap, source = cmds._signed_outstanding_cap(
        argparse.Namespace(campaign=PILOT, root=root), {**hooks, "runtime_config": {"outstanding_cap": 1024}})
    assert (cap, source) == (1024, "runtime_config.outstanding_cap")


def test_ungated_commands_are_not_checked(frozen_pilot) -> None:
    root, _campaign_dir, hooks = frozen_pilot
    probe_calls: list[int] = []
    h = {**hooks, "open_file_limit_probe": lambda: probe_calls.append(1) or (16, 16)}
    for cmd in ("status", "verify", "export", "freeze"):
        assert cmds._open_file_limit_gate(cmd, argparse.Namespace(campaign=PILOT, root=root), h) is None
    assert probe_calls == []
    assert resource.RLIMIT_NOFILE is not None
