"""Test-run policy for slow tests (decision of 2026-11-21, pass 2e T3).

``@pytest.mark.slow`` marks the T3 rental-day chain tests (about 13 minutes each on the Mac). They
are left out of routine runs (a bare ``pytest`` or ``pytest tests``) and reported as deselected. They
run when their file or node id is named on the command line, and always with ``--gate``.

``--gate`` is mandatory at T8, T9 and before every image build. Under ``--gate`` a slow test may not
skip: a missing prerequisite fails the test, so the gate evidence shows them ``passed``, never
``skipped``. Do not shorten the fake engine's service time to save time; it is the measured safety margin.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

GATE_ENV = "PAPER1_TEST_GATE"
# Only for tests/test_slow_test_policy.py, which checks that the T3 test itself still fails on a
# missing prerequisite under --gate (the early check would stop the run first).
GATE_EARLY_CHECK_OFF_ENV = "PAPER1_TEST_GATE_NO_EARLY_CHECK"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--gate", action="store_true", default=False,
                     help="gate run (T8, T9, before an image build): run slow tests; they may not skip")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: long T3 chain test; deselected in routine runs, required at gates")
    config.addinivalue_line("markers", "basetemp_disk(kind): the disk tmp_path must be on; 'local' is probed "
                                       "before the test (tests/basetemp_disk.py, K5 of 2026-12-02)")
    if config.getoption("--gate"):
        os.environ[GATE_ENV] = "1"


def gate_mode() -> bool:
    return os.environ.get(GATE_ENV) == "1"


def _gate_fail_fast_on_t3_prerequisites(items: list[pytest.Item]) -> None:
    """Review of 2026-11-22: a gate run stops before the suite starts when the T3 chain cannot run,
    e.g. no prepared assets for the current release digest. Twice a 70-minute T8 ended with the T3
    test failing on that prerequisite after 0.007 s. The T3 test still fails on it by itself."""
    if not any(Path(str(item.path)).name == "test_t3_rental_day_chain.py" for item in items):
        return
    from tests.t3_fake_vllm import chain

    missing = chain.missing_prerequisites()
    if missing:
        pytest.exit("gate stopped before the suite: T3 chain prerequisites missing: " + "; ".join(missing),
                    returncode=4)


def _named_on_command_line(item: pytest.Item, config: pytest.Config) -> bool:
    item_file = Path(str(item.path)).resolve()
    for arg in config.args:
        target = Path(str(arg).split("::", 1)[0])
        if not target.is_absolute():
            target = Path(config.invocation_params.dir) / target
        if target.resolve() == item_file:
            return True
    return False


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--gate"):
        if not config.getoption("collectonly") and os.environ.get(GATE_EARLY_CHECK_OFF_ENV) != "1":
            _gate_fail_fast_on_t3_prerequisites(items)
        return
    keep, deselected = [], []
    for item in items:
        if item.get_closest_marker("slow") is not None and not _named_on_command_line(item, config):
            deselected.append(item)
        else:
            keep.append(item)
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = keep


@pytest.fixture(autouse=True)
def _basetemp_disk_check(request: pytest.FixtureRequest) -> None:
    """K5 (2026-12-02): a test marked ``basetemp_disk("local")`` fails in setup, with the measured persist
    time, when its tmp_path is on a slow disk (tests/basetemp_disk.py)."""
    marker = request.node.get_closest_marker("basetemp_disk")
    if marker is None:
        return
    from tests import basetemp_disk

    kind = marker.args[0] if marker.args else None
    if kind != basetemp_disk.LOCAL:
        raise ValueError(f"basetemp_disk marker: unknown kind {kind!r}")
    problem = basetemp_disk.local_disk_problem(request.getfixturevalue("tmp_path"))
    if problem is not None:
        pytest.fail(problem, pytrace=False)
