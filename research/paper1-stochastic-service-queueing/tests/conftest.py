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


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--gate", action="store_true", default=False,
                     help="gate run (T8, T9, before an image build): run slow tests; they may not skip")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: long T3 chain test; deselected in routine runs, required at gates")
    if config.getoption("--gate"):
        os.environ[GATE_ENV] = "1"


def gate_mode() -> bool:
    return os.environ.get(GATE_ENV) == "1"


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
