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
        # by the signed uniform-cap amendment X1 (2026-11-25): the v4 check probe's 480 s / 120 s window
        "poisson_window_duration_s": 480.0, "poisson_window_seconds": 480.0, "poisson_subwindow_seconds": 120.0,
        "poisson_dispatch_duration_s": 480.0, "poisson_telemetry_samples": 480,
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
    cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, poisson_window_seconds=480, port=8000.0), tmp_path)  # by the signed uniform-cap amendment X1 (2026-11-25)


def test_fixture_configs_are_not_judged(tmp_path: Path) -> None:
    cmds.validate_v4_runtime_config(dict(DIFFERENT), tmp_path)  # no init-written schema: not a v4 production config


# ---- measurement-affecting keys with no second source (decision of 2026-11-21) ------------------

NOT_DEFAULT = {
    "r0_warmup_s": 5.0,
    "r0_window_s": 20.0,
    "deadline_cal_time_scale": 0.1,
    "allow_compressed_calibration_time": True,
    "r0_max_requests": 50,
    "poisson_probe_requests": 100,
    "seed": 7,
    "server_seed": 7,
    "e0_requests": 2,
    "state_probe_requests": 4,
}


def test_the_default_only_keys_are_the_expected_set() -> None:
    assert set(cmds.V4_DEFAULT_ONLY_KEYS) == set(NOT_DEFAULT)


@pytest.mark.parametrize("key", sorted(NOT_DEFAULT))
def test_a_measurement_key_that_is_not_its_default_is_refused(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match=f"RUNTIME_CONFIG_MEASUREMENT_KEY_NOT_DEFAULT: {key}="):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, **{key: NOT_DEFAULT[key]}), tmp_path)


@pytest.mark.parametrize(
    "change",
    [{"poisson_probe_requests": None}, {"deadline_cal_time_scale": True}, {"e0_requests": "4"}, {"seed": 0}],
)
def test_presence_or_type_tricks_are_refused(tmp_path: Path, change: dict) -> None:
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_MEASUREMENT_KEY_NOT_DEFAULT"):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, **change), tmp_path)


def test_defaults_written_explicitly_pass(tmp_path: Path) -> None:
    cmds.validate_v4_runtime_config(
        _v4_runtime_config(tmp_path, r0_warmup_s=30, r0_window_s=120.0,
                           deadline_cal_time_scale=1, allow_compressed_calibration_time=False,
                           r0_max_requests=None, seed=None, server_seed=None, e0_requests=4.0,
                           state_probe_requests=2),
        tmp_path,
    )


def test_the_r0_defaults_are_the_calibration_constants() -> None:
    from paper1.nvidia_calibration import R0_WARMUP_SECONDS, R0_WINDOW_SECONDS

    assert (cmds.V4_DEFAULT_ONLY_KEYS["r0_warmup_s"], cmds.V4_DEFAULT_ONLY_KEYS["r0_window_s"]) == (
        R0_WARMUP_SECONDS, R0_WINDOW_SECONDS)


# T9 follow-up (2026-11-22): the outstanding cap has one source, the signed TOML [limits].
@pytest.mark.parametrize(
    "overlay",
    [{"outstanding_cap": 1024}, {"max_outstanding_requests": 256}, {"outstanding_cap": 512.0},
     {"limits": {"outstanding_cap": 1024}}],
)
def test_an_outstanding_cap_that_differs_from_the_signed_toml_is_refused(tmp_path: Path, overlay: dict) -> None:
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_DIVERGES_FROM_SIGNED"):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, **overlay), tmp_path)


def test_an_outstanding_cap_equal_to_the_signed_toml_passes(tmp_path: Path) -> None:
    cmds.validate_v4_runtime_config(
        _v4_runtime_config(tmp_path, outstanding_cap=512, max_outstanding_requests=512), tmp_path)
