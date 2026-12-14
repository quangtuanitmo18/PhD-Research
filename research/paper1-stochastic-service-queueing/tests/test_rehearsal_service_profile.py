"""R2 run 3 fast fake-engine profile (researcher approval in chat 2026-12-14, addendum to the R2 run 3 brief).

R2 run 2 measured that about 88 % of the DEV and DEV-3B collect time was the signed 200-completion warm-up per run at
the main chain's ``SERVICE_TIME_ESTIMATE_ENV`` (200 ms + 10 ms/token, about 5.3 s per request). The driver gets one
option, ``--service-profile {estimate,scenario}``: ``estimate`` (the default) keeps every step byte-identical;
``scenario`` gives every step that took ``SERVICE_TIME_ESTIMATE_ENV`` (estimate, ``qualify --model``, collect,
closing-check) the scenario profile of ``chain.scenario_service_time_env`` (1 000 ms + 0.4 ms/token, lengthened when
the measured load-generator ceiling is too low). Test harness only: no change to ``src/paper1``, configs, signed
values or the warm-up count.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.t3_fake_vllm import chain
from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_contingent_stages import _Recorder

# every step that passed chain.SERVICE_TIME_ESTIMATE_ENV before the option existed
SERVICE_STEPS = (f"{drv.DEV}.estimate", f"{drv.DEV}.collect", f"{drv.DEV_3B}.estimate", f"{drv.DEV_3B}.collect",
                 f"{drv.FINAL}.qualify-main7b", f"{drv.FINAL}.collect-sealed-main7b",
                 f"{drv.FINAL}.qualify-external3b", f"{drv.FINAL}.collect-sealed-external3b",
                 f"{drv.FINAL}.closing-check")


def _fake_keys(env: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in env.items() if k in ("FAKE_VLLM_BASE_MS", "FAKE_VLLM_PER_TOKEN_MS")}


def test_the_option_is_split_off_and_defaults_to_estimate() -> None:
    opts, rest = drv.split_service_profile_option(["--lose-open-dev-selection-run", "--service-profile", "scenario",
                                                   "--topup", "OPEN-DEV/RHO092"])
    assert opts == {"service_profile": "scenario"}
    assert rest == ["--lose-open-dev-selection-run", "--topup", "OPEN-DEV/RHO092"]
    assert drv.split_service_profile_option(["--topup", "OPEN-DEV/RHO092"]) == (
        {"service_profile": "estimate"}, ["--topup", "OPEN-DEV/RHO092"])


def test_an_unknown_profile_is_refused() -> None:
    with pytest.raises(ValueError, match="SERVICE_PROFILE_UNKNOWN"):
        drv.split_service_profile_option(["--service-profile", "fast"])


def test_the_default_keeps_the_estimate_env_on_every_step(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    r.all()
    for step in SERVICE_STEPS:
        assert _fake_keys(r.call(step)[2]) == chain.SERVICE_TIME_ESTIMATE_ENV, step
    assert "service-profile" not in [row["step"] for row in r.outcome_rows()]


def test_the_scenario_profile_reaches_every_step_that_took_the_estimate_env(tmp_path: Path) -> None:
    scenario = chain.scenario_service_time_env(400.0)
    r = _Recorder(tmp_path)
    r.set_service_env(scenario)
    r.all()
    for step in SERVICE_STEPS:
        assert _fake_keys(r.call(step)[2]) == scenario, step
    # only the four kinds of step change: plain qualify keeps the chain's own env (no extra service env)
    assert _fake_keys(r.call(f"{drv.DEV}.qualify")[2]) == {}


def test_the_profile_env_measures_the_ceiling_only_for_scenario() -> None:
    calls: list[int] = []

    def measure() -> dict:
        calls.append(1)
        return {"ceiling_requests_per_s": 400.0}

    env, info = drv.service_profile_env("estimate", measure)
    assert env == chain.SERVICE_TIME_ESTIMATE_ENV and calls == [] and info["profile"] == "estimate"
    env, info = drv.service_profile_env("scenario", measure)
    assert calls == [1]
    assert env == chain.scenario_service_time_env(400.0) == {"FAKE_VLLM_BASE_MS": "1000", "FAKE_VLLM_PER_TOKEN_MS": "0.4"}
    assert info["ceiling_requests_per_s"] == 400.0 and info["env"] == env


def test_a_low_ceiling_lengthens_the_scenario_base() -> None:
    env, _info = drv.service_profile_env("scenario", lambda: {"ceiling_requests_per_s": 16.0})
    assert env == chain.scenario_service_time_env(16.0)
    assert int(env["FAKE_VLLM_BASE_MS"]) > 1000
