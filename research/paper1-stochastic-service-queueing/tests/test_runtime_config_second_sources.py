"""One number, one source (decisions of 2026-11-21: T3 stage 3 and the INTENDED_DEFAULT audit).

T3 stage 3 found a probe that ran 20 s and was judged against CalibrationConfig's 120 s. The audit
found more runtime-config keys whose number also lives in a second source. A v4 runtime-config whose
value differs from the second source is refused by ``validate_v4_runtime_config``. Absent keys, or
keys equal to the second source, pass; no measured value changes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from tests.test_nvidia_pass2e_runtime_sources import _v4_runtime_config

DIFFERENT = {
    "poisson_window_duration_s": 20.0,
    "poisson_window_seconds": 20.0,
    "poisson_subwindow_seconds": 5.0,
    "poisson_dispatch_duration_s": 60.0,
    "poisson_telemetry_samples": 20,
    "overhead_setup_attempts": 2,
    "overhead_measured_attempts": 8,
    "parity_tolerance_ms": 1.0,
    "r0_concurrency": 8,
    "port": 8001,
    "base_url": "http://127.0.0.1:8001/v1",
    "generation_contract": {"top_p": 0.9},
}


def test_the_second_sources_are_the_expected_values() -> None:
    assert cmds.second_source_values() == {
        "poisson_window_duration_s": 120.0, "poisson_window_seconds": 120.0, "poisson_subwindow_seconds": 30.0,
        "poisson_dispatch_duration_s": 120.0, "poisson_telemetry_samples": 120,
        "overhead_setup_attempts": 20, "overhead_measured_attempts": 64, "parity_tolerance_ms": 1e-3,
        "r0_concurrency": 16, "port": 8000, "base_url": "http://127.0.0.1:8000/v1", "generation_contract": {},
    }
    assert set(DIFFERENT) == set(cmds.second_source_values())


@pytest.mark.parametrize("key", sorted(DIFFERENT))
def test_a_value_that_differs_from_its_second_source_is_refused(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match=f"RUNTIME_CONFIG_SECOND_SOURCE_DIVERGES: {key}="):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, **{key: DIFFERENT[key]}), tmp_path)


@pytest.mark.parametrize("bad", ["120", True, 120.5])
def test_wrong_types_are_refused(tmp_path: Path, bad: object) -> None:
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_SECOND_SOURCE_DIVERGES"):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, poisson_telemetry_samples=bad), tmp_path)


def test_absent_or_equal_values_pass(tmp_path: Path) -> None:
    cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path), tmp_path)
    cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, **cmds.second_source_values()), tmp_path)
    cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, poisson_window_seconds=120, port=8000.0), tmp_path)


def test_fixture_configs_are_not_judged(tmp_path: Path) -> None:
    cmds.validate_v4_runtime_config(dict(DIFFERENT), tmp_path)  # no init-written schema: not a v4 production config
