"""The timed spool-pull loop and the hand-over note (reviewer round-20 ruling C.2 (1)(i)-(ii); P1 02c6961 §10a-§10b).

``docs/plans/2026-12-05-paper1-main-rental-scripts/mr-spool-pull-loop.sh`` is P1 §10a's text (only its first comment line
differs). Dry-run tests: (a) against a stub ``mr-mac.sh`` (a copy of the loop beside the stub, since the loop calls
``$HERE/mr-mac.sh``); (b) the loop in place with the real ``mr-mac.sh`` under ``MR_DRYRUN=1`` and a scratch ``HOME``
(no ssh, no rsync). Plus ``mr-mac.sh set-campaign`` (the file the loop reads) and ``mr-mac.sh handover``.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts"
LOOP = SCRIPTS / "mr-spool-pull-loop.sh"
P1_REF = "P1 02c6961 §10a"
DEV = "nvidia-campaign-v4-dev"

# The stub: logs its call, prints what STUB_OUT says, exits STUB_RC; after STUB_STOP_AFTER calls it touches the stop
# file, so the loop ends after that many pulls.
STUB = """#!/bin/bash
echo "$MR_CAMPAIGN_ID $*" >> "$MR_DIR/stub-calls.txt"
n=$(wc -l < "$MR_DIR/stub-calls.txt")
[ "$n" -ge "${STUB_STOP_AFTER:-1}" ] && touch "$MR_DIR/spool-pull-loop.stop"
printf '%s\\n' "${STUB_OUT:-pull rc=0 new_units=1}"
exit "${STUB_RC:-0}"
"""


def _stub_dir(tmp: Path) -> Path:
    d = tmp / "scripts"
    d.mkdir()
    shutil.copy2(LOOP, d / LOOP.name)
    (d / "mr-mac.sh").write_text(STUB, encoding="utf-8")
    (d / "mr-mac.sh").chmod(0o755)
    return d


def _env(mr_dir: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MR_", "STUB_"))}
    return {**env, "MR_DIR": str(mr_dir), "MR_HOST": "pod.invalid", "MR_PORT": "1", "MR_PULL_EVERY_S": "0", **extra}


def _loop(script_dir: Path, env: dict[str, str], timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(script_dir / LOOP.name)], env=env, capture_output=True, text=True,
                          check=False, timeout=timeout)


def test_the_loop_is_p1s_text_and_parses() -> None:
    text = LOOP.read_text(encoding="utf-8")
    assert os.access(LOOP, os.X_OK)
    assert subprocess.run(["bash", "-n", str(LOOP)], check=False).returncode == 0
    lines = text.splitlines()
    assert P1_REF in lines[1] and "Not in the release." in lines[1]
    for needle in ('mkdir "$LOCK" 2>/dev/null || { echo "STOP: a loop already holds $LOCK"; exit 3; }',
                   'out=$(MR_CAMPAIGN_ID="$cid" "$HERE/mr-mac.sh" spool-pull 2>&1); rc=$?',
                   'EVERY=${MR_PULL_EVERY_S:-7200}', 'while [ ! -e "$MR_DIR/spool-pull-loop.stop" ]; do'):
        assert needle in text, needle
    # it never writes on the pod, never acts on the balance, never signs (P1 §10a)
    for word in ("ssh", "balance", "stop-after-run", "p1_sign", "pkill"):
        assert word not in "\n".join(ln for ln in lines if not ln.startswith("#")), word


def test_the_loop_pulls_the_current_campaign_and_logs_each_pull(tmp_path: Path) -> None:
    d = _stub_dir(tmp_path)
    mr = tmp_path / "mr"
    mr.mkdir()
    (mr / "current-campaign").write_text(DEV + "\n", encoding="utf-8")
    done = _loop(d, _env(mr, STUB_STOP_AFTER="2"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert (mr / "stub-calls.txt").read_text(encoding="utf-8").splitlines() == [f"{DEV} spool-pull"] * 2
    log = (mr / "spool-pull-loop.log").read_text(encoding="utf-8").splitlines()
    assert [ln.split(" ", 1)[1] for ln in log[0::2]] == [f"campaign={DEV} rc=0"] * 2
    assert log[1::2] == ["pull rc=0 new_units=1"] * 2
    assert not (mr / "spool-pull-loop.lock").exists()  # released at exit
    assert not list(mr.glob("ATTENTION-*"))


def test_a_failed_pull_and_a_floor_action_leave_attention_files(tmp_path: Path) -> None:
    d = _stub_dir(tmp_path)
    mr = tmp_path / "mr"
    mr.mkdir()
    (mr / "current-campaign").write_text(DEV + "\n", encoding="utf-8")
    done = _loop(d, _env(mr, STUB_RC="3", STUB_OUT="NO SUCCESSFUL PULL FOR 12 H. FLOOR ACTION: write STOP_AFTER_RUN"))
    assert done.returncode == 0
    assert len((mr / "ATTENTION-spool-pull-failed").read_text(encoding="utf-8").splitlines()) == 1
    assert len((mr / "ATTENTION-floor-action").read_text(encoding="utf-8").splitlines()) == 1
    assert "rc=3" in (mr / "spool-pull-loop.log").read_text(encoding="utf-8")


def test_no_campaign_no_pull_and_a_stop_file_ends_the_loop_at_once(tmp_path: Path) -> None:
    d = _stub_dir(tmp_path)
    mr = tmp_path / "mr"
    mr.mkdir()
    (mr / "spool-pull-loop.stop").touch()
    done = _loop(d, _env(mr))
    assert done.returncode == 0 and not (mr / "stub-calls.txt").exists() and not (mr / "spool-pull-loop.log").exists()
    # without current-campaign the loop only waits: start it, let it spin, then stop it
    (mr / "spool-pull-loop.stop").unlink()
    proc = subprocess.Popen(["bash", str(d / LOOP.name)], env=_env(mr, MR_PULL_EVERY_S="0.2"))
    try:
        _wait_for(mr / "spool-pull-loop.lock" / "pid")
        time.sleep(0.6)
        (mr / "spool-pull-loop.stop").touch()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    assert not (mr / "stub-calls.txt").exists()


def _wait_for(path: Path, timeout: float = 10) -> None:
    t0 = time.monotonic()
    while not path.exists():
        assert time.monotonic() - t0 < timeout, f"{path} not written"
        time.sleep(0.05)


def test_one_loop_only_and_a_kill_releases_the_lock(tmp_path: Path) -> None:
    d = _stub_dir(tmp_path)
    mr = tmp_path / "mr"
    mr.mkdir()
    (mr / "current-campaign").write_text(DEV + "\n", encoding="utf-8")
    proc = subprocess.Popen(["bash", str(d / LOOP.name)], env=_env(mr, MR_PULL_EVERY_S="30", STUB_STOP_AFTER="99"))
    try:
        _wait_for(mr / "spool-pull-loop.log")
        second = _loop(d, _env(mr))
        assert second.returncode == 3 and "STOP: a loop already holds" in second.stdout
        pid = int((mr / "spool-pull-loop.lock" / "pid").read_text(encoding="utf-8"))
        assert pid == proc.pid
        os.kill(pid, signal.SIGTERM)  # P1 §10a: "kill the PID in $MR_DIR/spool-pull-loop.lock/pid"
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert not (mr / "spool-pull-loop.lock").exists()


def test_the_loop_in_place_with_the_real_mr_mac_dry_run(tmp_path: Path) -> None:
    """MR_DRYRUN=1: mr-mac.sh prints the rsync instead of running it, ingests the (empty) local spool, logs the pull."""
    mr = tmp_path / "mr"
    mr.mkdir()
    env = _env(mr, HOME=str(tmp_path / "home"), MR_DRYRUN="1", MR_PY=sys.executable, MR_CAMPAIGN_ID=DEV,
               MR_PULL_EVERY_S="0.5")
    for sub in ("collect-start", "set-campaign"):
        r = subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), sub], env=env, capture_output=True, text=True, check=False)
        assert r.returncode == 0, r.stdout + r.stderr
    assert (mr / "current-campaign").read_text(encoding="utf-8") == DEV + "\n"
    loop_env = {k: v for k, v in env.items() if k != "MR_CAMPAIGN_ID"}  # the loop names the campaign itself
    proc = subprocess.Popen(["bash", str(LOOP)], env=loop_env)
    try:
        _wait_for(mr / "spool-pulls.jsonl", timeout=60)
        (mr / "spool-pull-loop.stop").touch()
        assert proc.wait(timeout=60) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    log = (mr / "spool-pull-loop.log").read_text(encoding="utf-8")
    assert f"campaign={DEV} rc=0" in log and "DRYRUN nice -n 19 rsync" in log and "pull rc=0" in log
    pulls = [json.loads(x) for x in (mr / "spool-pulls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert pulls[0]["rc"] == 0 and pulls[0]["new_units"] == 0
    assert not list(mr.glob("ATTENTION-*")) and not (mr / "spool-pull-loop.lock").exists()


def test_set_campaign_refuses_a_bad_id(tmp_path: Path) -> None:
    env = _env(tmp_path, HOME=str(tmp_path), MR_CAMPAIGN_ID="nvidia-campaign-v4-pilot")
    r = subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), "set-campaign"], env=env, capture_output=True, text=True,
                       check=False)
    assert r.returncode == 3 and "bad MR_CAMPAIGN_ID" in r.stdout and not (tmp_path / "current-campaign").exists()


# ---- (ii) the hand-over note --------------------------------------------------------------------------------------


def _handover(mr: Path, *pairs: str) -> subprocess.CompletedProcess:
    env = _env(mr, HOME=str(mr), MR_CAMPAIGN_ID=DEV, MR_PY=sys.executable)
    return subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), "handover", *pairs], env=env, capture_output=True,
                          text=True, check=False)


def test_handover_writes_every_p1_field_and_merges_updates(tmp_path: Path) -> None:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import mr_checks
    finally:
        sys.path.remove(str(SCRIPTS))
    assert len(mr_checks.HANDOVER_FIELDS) == 12  # P1 §10b table rows
    r = _handover(tmp_path, "step=R8 nvidia-campaign-v4-dev", "next_command=paper1ctl collect --campaign x | y")
    assert r.returncode == 0, r.stdout + r.stderr
    r = _handover(tmp_path, "balance=120 USD at 2026-12-20T10:00:00Z")
    assert r.returncode == 0
    data = json.loads((tmp_path / "handover.json").read_text(encoding="utf-8"))
    assert data["step"] == "R8 nvidia-campaign-v4-dev" and data["balance"].startswith("120 USD")
    assert data["next_command"] == "paper1ctl collect --campaign x | y" and data["updated"].endswith("Z")
    md = (tmp_path / "HANDOVER.md").read_text(encoding="utf-8")
    for label in mr_checks.HANDOVER_FIELDS.values():
        assert f"| {label} |" in md, label
    assert "paper1ctl collect --campaign x \\| y" in md  # the table stays a table
    assert not list(tmp_path.glob(".*.tmp.*"))  # written through a temp file and a rename


@pytest.mark.parametrize("pairs", [("nokey",), ("updated=x",), ("colour=red",), ()])
def test_handover_refuses_unknown_fields_and_writes_nothing(tmp_path: Path, pairs: tuple[str, ...]) -> None:
    r = _handover(tmp_path, *pairs)
    assert r.returncode == 3 and r.stdout.startswith("STOP: HANDOVER_")
    assert not (tmp_path / "HANDOVER.md").exists() and not (tmp_path / "handover.json").exists()
