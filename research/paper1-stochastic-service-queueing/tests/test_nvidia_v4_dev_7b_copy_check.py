"""Spec v4 S6 (review of 2026-11-15): before the FINAL scenario freeze of a campaign v4, the 7B
values copied into the 3B calibration freeze must equal the 7B DEV freeze byte for byte."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_calibration import (
    DeadlineCalibrationRun,
    ProbeObservation,
    SkeletonSchedule,
    capacity_search,
    freeze_rates_and_deadlines,
    scenario_freeze_to_dict,
)
from tests.test_nvidia_calibration import calibration_config, make_probe_obs

V4_FINAL = "nvidia-campaign-v4-final"
CONFIGS = Path(__file__).resolve().parents[1] / "configs"
RT = {"dev_scenario_freeze_path": "manifest/dev-scenario-freeze.json",
      "dev3b_scenario_freeze_path": "manifest/dev3b-scenario-freeze.json"}


class _Probe:
    def __init__(self, r0: float) -> None:
        self._r0 = r0

    def measure_closed_loop_r0(self) -> float:
        return self._r0

    def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
        if rate_rps <= self._r0 * 1.25:
            return make_probe_obs(rate_rps)
        return make_probe_obs(rate_rps, completed=900, attempted=1200)


def _freezes(*, r0_7b_in_3b: float = 8.0) -> tuple[dict, dict]:
    """The DEV freeze (7B only) and the 3B calibration freeze (both models), as the freeze
    command builds them; the 3B one reuses the 7B calibration unless ``r0_7b_in_3b`` differs."""
    def cap(model: str, r0: float):
        return capacity_search(_Probe(r0), calibration_config(model_id=model))

    dl_7b = DeadlineCalibrationRun("main7b", "DEADLINE-CAL", 101, 1100, 1050,
                                   tuple(float(100 + (i % 900)) for i in range(1050)), "1" * 64)
    dl_3b = DeadlineCalibrationRun("external3b", "DEADLINE-CAL", 101, 1100, 1040,
                                   tuple(float(50 + (i % 450)) for i in range(1040)), "2" * 64)
    dev = freeze_rates_and_deadlines(
        capacities={"main7b": cap("main7b", 8.0)}, deadline_calibrations={"main7b": dl_7b},
        skeletons=(SkeletonSchedule("dev-open-dev-rho040-s11", "main7b", "OPEN-DEV", 0.40, (0.5, 1.5, 3.0), "a" * 64),),
        operator_cost_approved=True, include_deadline_quantiles=True,
    )
    dev3b = freeze_rates_and_deadlines(
        capacities={"main7b": cap("main7b", r0_7b_in_3b), "external3b": cap("external3b", 16.0)},
        deadline_calibrations={"main7b": dl_7b, "external3b": dl_3b},
        skeletons=(SkeletonSchedule("dev3b-open-dev-3b-rho075-s11", "external3b", "OPEN-DEV-3B", 0.75, (0.4, 1.2, 2.0), "b" * 64),),
        operator_cost_approved=True, include_deadline_quantiles=True,
    )
    return scenario_freeze_to_dict(dev), scenario_freeze_to_dict(dev3b)


def _campaign(tmp_path: Path, dev: dict | None, dev3b: dict | None) -> Path:
    camp = tmp_path / V4_FINAL
    (camp / "manifest").mkdir(parents=True)
    (camp / "qualification").mkdir()
    for name, payload in (("dev-scenario-freeze.json", dev), ("dev3b-scenario-freeze.json", dev3b)):
        if payload is not None:
            (camp / "manifest" / name).write_text(json.dumps(payload), encoding="utf-8")
    return camp


def test_identical_7b_copy_is_accepted(tmp_path: Path) -> None:
    dev, dev3b = _freezes()
    assert dev["capacities_rps"]["main7b"] == dev3b["capacities_rps"]["main7b"]
    assert sorted(dev3b["capacities_rps"]) == ["external3b", "main7b"]
    assert cmds.v4_dev_7b_copy_refusal(_campaign(tmp_path, dev, dev3b), {}, RT) is None


def test_a_different_7b_calibration_in_the_3b_freeze_is_refused(tmp_path: Path) -> None:
    dev, dev3b = _freezes(r0_7b_in_3b=8.4)  # a re-measured 7B capacity inside the 3B campaign
    message = cmds.v4_dev_7b_copy_refusal(_campaign(tmp_path, dev, dev3b), {}, RT)
    assert message.startswith("freeze refused: the 7B values copied into the 3B calibration freeze differ")
    assert "capacities_rps" in message and "capacity_evidence_sha256" in message
    assert "deadline_grids_ms" not in message  # the deadline calibration was the same


def test_missing_paths_tampered_files_and_escapes_are_refused(tmp_path: Path) -> None:
    dev, dev3b = _freezes()
    camp = _campaign(tmp_path, dev, dev3b)
    assert "needs dev_scenario_freeze_path" in cmds.v4_dev_7b_copy_refusal(camp, {}, {})
    assert "needs dev3b_scenario_freeze_path" in cmds.v4_dev_7b_copy_refusal(
        camp, {}, {"dev_scenario_freeze_path": RT["dev_scenario_freeze_path"]}
    )
    outside = cmds.v4_dev_7b_copy_refusal(camp, {}, {**RT, "dev3b_scenario_freeze_path": "../elsewhere.json"})
    assert "is not a verified scenario freeze" in outside
    # the 7B capacity edited in the copy without re-hashing: the file's own digest fails
    edited = copy.deepcopy(dev3b)
    edited["capacities_rps"]["main7b"] += 0.000001
    tampered = cmds.v4_dev_7b_copy_refusal(_campaign(tmp_path / "t", dev, edited), {}, RT)
    assert "dev3b_scenario_freeze_path is not a verified scenario freeze" in tampered
    assert "digest mismatch" in tampered
    # a 7B grid value edited: refused even earlier, the q-labels no longer sit on the grid
    grid_edit = copy.deepcopy(dev3b)
    grid_edit["deadline_grids_ms"]["main7b"][0] += 0.000001
    off_grid = cmds.v4_dev_7b_copy_refusal(_campaign(tmp_path / "g", dev, grid_edit), {}, RT)
    assert "is not a verified scenario freeze" in off_grid and "outside the deadline grid" in off_grid
    absent = cmds.v4_dev_7b_copy_refusal(_campaign(tmp_path / "a", dev, None), {}, RT)
    assert "is not a verified scenario freeze" in absent


def test_final_freeze_command_refuses_without_the_two_dev_freezes(tmp_path: Path, capsys) -> None:
    camp = _campaign(tmp_path, None, None)
    approvals = tmp_path / "approvals.json"
    approvals.write_text(json.dumps({"operator_cost_approved": True, "manifest_sha256": "0" * 64}), encoding="utf-8")
    code = cmds.campaign_main(
        ["freeze", "--campaign", V4_FINAL, "--root", str(tmp_path), "--approvals", str(approvals)],
        runtime_hooks={"campaign_config_path": str(CONFIGS / f"{V4_FINAL}.toml")},
    )
    assert code == 2
    assert "freeze refused: campaign v4 FINAL freeze needs dev_scenario_freeze_path" in capsys.readouterr().err
    assert not (camp / "qualification" / "scenario-freeze.json").exists()
    # a DEV campaign is not gated by this rule
    dev_dir = tmp_path / "nvidia-campaign-v4-dev"
    (dev_dir / "manifest").mkdir(parents=True)
    cmds.campaign_main(
        ["freeze", "--campaign", "nvidia-campaign-v4-dev", "--root", str(tmp_path), "--approvals", str(approvals)],
        runtime_hooks={"campaign_config_path": str(CONFIGS / "nvidia-campaign-v4-dev.toml")},
    )
    assert "dev_scenario_freeze_path" not in capsys.readouterr().err


@pytest.mark.parametrize("key", ["capacities_rps", "deadline_grids_ms", "deadline_source_sha256"])
def test_3b_freeze_without_a_7b_entry_is_refused(tmp_path: Path, key: str) -> None:
    dev, dev3b = _freezes()
    stripped = {**dev3b, key: {k: v for k, v in dev3b[key].items() if k != "main7b"}}
    message = cmds.v4_dev_7b_copy_refusal(_campaign(tmp_path, dev, stripped), {}, RT)
    assert message.startswith("freeze refused:")
