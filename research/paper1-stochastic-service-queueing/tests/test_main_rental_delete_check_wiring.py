"""Round 28 C.1: P1 R21 sheet <-> mr-mac.sh delete-check driver <-> mr_checks.py delete-check."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

P1 = Path(__file__).resolve().parents[1]
SCRIPTS = P1 / "docs" / "plans" / "2026-12-05-paper1-main-rental-scripts"
P1_DRAFT = Path("/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/"
                "paper1-stochastic-service-queueing/docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md")
BASE3 = ["nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final"]


def test_p1_r21_names_the_driver_step():
    if not P1_DRAFT.is_file():
        pytest.skip(f"records worktree file absent: {P1_DRAFT}")
    r21 = [ln for ln in P1_DRAFT.read_text().splitlines() if ln.startswith("| R21 ")]
    assert len(r21) == 1
    assert "mr-mac.sh delete-check" in r21[0]
    r22 = [ln for ln in P1_DRAFT.read_text().splitlines() if ln.startswith("| R22 ")]
    assert "R21 passes in full" in r22[0]


def test_driver_has_the_step_calling_mr_checks():
    t = (SCRIPTS / "mr-mac.sh").read_text()
    assert "\ndelete-check)" in t
    body = t.split("\ndelete-check)", 1)[1].split("\nhandover)", 1)[0]
    assert "$CHK delete-check" in body and "mr_checks.py" in t


def _run(tmp_path, *args):
    env = {**os.environ, "MR_DIR": str(tmp_path / "mr"), "MR_CAMPAIGN_ID": BASE3[0], "HOME": str(tmp_path / "home"),
           "MR_COPIES_ROOT": str(tmp_path / "copies"), "MR_PY": os.environ.get("MR_PY", "python3")}
    return subprocess.run(["bash", str(SCRIPTS / "mr-mac.sh"), *args], env=env, capture_output=True, text=True, check=False)


def _tree(tmp_path, ids):
    for c in ids:
        m = tmp_path / "copies" / c / "manifest"
        m.mkdir(parents=True)
        (m / "campaign-ledger.json").write_text("{}")


def test_end_to_end_delete_check(tmp_path):
    _tree(tmp_path, BASE3)
    for c in BASE3[:2]:
        assert _run(tmp_path, "verify-copy-log", c, "0").returncode == 0
    r = _run(tmp_path, "delete-check")  # final's verify-copy missing
    assert r.returncode == 3, r.stdout + r.stderr
    assert _run(tmp_path, "verify-copy-log", BASE3[2], "0").returncode == 0
    r = _run(tmp_path, "delete-check")
    assert r.returncode == 0, r.stdout + r.stderr
    (tmp_path / "mr" / "verify-copy.log").write_text("")  # no results at all
    assert _run(tmp_path, "delete-check").returncode == 3
    assert _run(tmp_path, "delete-check", str(tmp_path / "copies"), str(tmp_path / "nope.log")).returncode == 3
