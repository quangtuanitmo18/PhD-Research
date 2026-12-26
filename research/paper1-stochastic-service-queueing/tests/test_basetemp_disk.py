"""K5 (2026-12-02): the basetemp_disk("local") marker and its probe (tests/basetemp_disk.py)."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import basetemp_disk

FIVE = (
    ("tests.test_d4_o4_confirmed_timeout", "test_late_stop_owned_s1_s2_repeated"),
    ("tests.test_d4_interrupt_race", "test_execute_run_genuine_ceiling_during_await_still_records_budget_ceiling_exceeded"),
    ("tests.test_d4_closed_loop_stop", "test_the_stop_fires_late_by_at_most_the_interval"),
)
CONFTEST = Path(__file__).resolve().parent / "conftest.py"


def test_probe_measures_and_cleans_up(tmp_path: Path) -> None:
    assert basetemp_disk.persist_probe_ms(tmp_path) > 0
    assert list(tmp_path.iterdir()) == []


def test_a_fast_disk_passes_and_a_slow_one_is_named_with_its_value(tmp_path: Path) -> None:
    assert basetemp_disk.local_disk_problem(tmp_path, probe=lambda _d: 1.2) is None
    assert basetemp_disk.local_disk_problem(tmp_path, probe=lambda _d: basetemp_disk.LOCAL_DISK_PERSIST_MS) is None
    msg = basetemp_disk.local_disk_problem(tmp_path, probe=lambda _d: 96.4)
    assert msg is not None and "96.4 ms" in msg and str(tmp_path) in msg and "local disk" in msg


@pytest.mark.parametrize(("module", "name"), FIVE)
def test_the_five_t9_tests_state_their_disk(module: str, name: str) -> None:
    func = getattr(importlib.import_module(module), name)
    marks = [m for m in getattr(func, "pytestmark", []) if m.name == basetemp_disk.MARKER]
    assert [m.args for m in marks] == [(basetemp_disk.LOCAL,)]


def _run_with_real_conftest(tmp_path: Path, limit_ms: float) -> subprocess.CompletedProcess[str]:
    """A child pytest on two tests, with this repo's conftest and the limit set to ``limit_ms``."""
    project = Path(__file__).resolve().parents[1]
    case = tmp_path / "case"
    case.mkdir()
    (case / "conftest.py").write_text(
        CONFTEST.read_text("utf-8")
        + f"\n\nfrom tests import basetemp_disk as _probe\n_probe.LOCAL_DISK_PERSIST_MS = {limit_ms!r}\n",
        encoding="utf-8")
    (case / "test_case.py").write_text(
        "import pytest\n"
        "@pytest.mark.basetemp_disk('local')\n"
        "def test_needs_local(tmp_path):\n"
        "    pass\n"
        "def test_unmarked(tmp_path):\n"
        "    pass\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(project), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rE",
                           f"--basetemp={tmp_path / 'bt'}", str(case)],
                          cwd=case, env=env, capture_output=True, text=True, timeout=120, check=False)


def test_the_real_fixture_fails_setup_on_a_slow_disk(tmp_path: Path) -> None:
    done = _run_with_real_conftest(tmp_path, -1.0)  # every persist is "slow"
    assert done.returncode == 1, done.stdout[-2000:]
    assert "1 passed, 1 error" in done.stdout, done.stdout[-2000:]
    assert "needs its basetemp on a local disk" in done.stdout


def test_the_real_fixture_passes_on_a_fast_disk(tmp_path: Path) -> None:
    done = _run_with_real_conftest(tmp_path, 1e9)
    assert done.returncode == 0 and "2 passed" in done.stdout, done.stdout[-2000:]
