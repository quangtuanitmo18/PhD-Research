"""The slow-test policy of tests/conftest.py (decision of 2026-11-21).

Routine runs deselect ``slow`` tests. Naming the file runs them. ``--gate`` runs them and turns their
skip into a failure, so gate evidence can only show them passed.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
CHAIN = "tests/test_t3_rental_day_chain.py"


def _pytest(*args: str, tmp: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PAPER1_TEST_GATE"}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": os.pathsep.join(["src", "tests", "."])})
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--basetemp={tmp}", *args],
        cwd=PROJECT, env=env, capture_output=True, text=True, timeout=600, check=False,
    )


def test_routine_collection_deselects_slow_tests_and_gate_keeps_them(tmp_path: Path) -> None:
    routine = _pytest("--collect-only", "-q", "tests", tmp=tmp_path / "a")
    gate = _pytest("--collect-only", "-q", "--gate", "tests", tmp=tmp_path / "b")
    assert routine.returncode == 0 and gate.returncode == 0, routine.stdout[-2000:] + gate.stdout[-2000:]
    assert "deselected" in routine.stdout and CHAIN not in routine.stdout
    assert CHAIN + "::test_production_qualify_on_the_fake_engine" in gate.stdout
    assert "deselected" not in gate.stdout


def test_naming_the_file_runs_it(tmp_path: Path) -> None:
    named = _pytest("--collect-only", "-q", CHAIN, tmp=tmp_path / "c")
    assert named.returncode == 0 and "2 tests collected" in named.stdout, named.stdout[-2000:]


def test_a_gate_run_may_not_skip_t3(tmp_path: Path) -> None:
    # The early gate check (conftest) would stop the run before the test; switch it off here so that
    # the test's own refusal is what is checked.
    missing = {"T3_HARNESS_VENV": str(tmp_path / "no-venv"), "PAPER1_TEST_GATE_NO_EARLY_CHECK": "1"}
    routine = _pytest("-q", "-rs", CHAIN, tmp=tmp_path / "d", extra_env=missing)
    gate = _pytest("-q", "-rf", "--gate", CHAIN, tmp=tmp_path / "e", extra_env=missing)
    assert routine.returncode == 0 and "2 skipped" in routine.stdout, routine.stdout[-2000:]
    assert gate.returncode == 1 and "may not skip T3" in gate.stdout, gate.stdout[-2000:]
    if platform.system() == "Darwin":  # the full chain's Linux-only skip is the one allowed skip
        assert "1 failed, 1 skipped" in gate.stdout, gate.stdout[-2000:]
    else:
        assert "2 failed" in gate.stdout, gate.stdout[-2000:]


def test_a_gate_run_stops_before_the_suite_when_t3_prerequisites_are_missing(tmp_path: Path) -> None:
    """Review of 2026-11-22: the gate checks the T3 prerequisites (assets for the current release)
    before the 70-minute suite, not when the T3 test is reached."""
    missing = {"T3_ASSET_ROOT": str(tmp_path / "no-assets-here")}
    gate = _pytest("-q", "--gate", CHAIN, "tests/test_slow_test_policy.py::test_naming_the_file_runs_it",
                   tmp=tmp_path / "f", extra_env=missing)
    out = gate.stdout + gate.stderr
    assert gate.returncode == 4, out[-2000:]
    assert "gate stopped before the suite: T3 chain prerequisites missing" in out and "no-assets-here" in out
    assert " passed" not in out and " failed" not in out
