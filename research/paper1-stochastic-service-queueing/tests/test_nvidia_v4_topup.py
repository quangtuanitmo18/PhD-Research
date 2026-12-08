"""DR-4 §5 top-up campaign ``nvidia-campaign-v4-dev-topup`` (Plan A1 Tasks 9-10; post-signature batch
plan I4). Seed 113 is fixed by the signed pre-DEV note §4. The cell table is every TRAIN cell that feeds a
gate, 7B and 3B, incl. RHO020 of both models, the 3B loads and K12-3B (reviewer ruling 2026-12-08 Q4),
one TRAIN run each; the cells actually run are named in ``manifest/topup-selection.json``."""

from __future__ import annotations

import inspect
import json
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_contract as nc
from paper1 import nvidia_release as rel
from paper1.nvidia_capacity_qualification import QUALIFICATION_SEEDS
from paper1.nvidia_contract import Split, expand_runs, load_campaign

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = ROOT / "configs"
TOPUP = nc.V4_TOPUP_CAMPAIGN_ID
TOPUP_TOML = CONFIGS / f"{TOPUP}.toml"

# Reviewer ruling 2026-12-08 Q4 (A1 Task 9 named the nine 7B cells; Q4 adds 7B RHO020 and the 3B cells)
EXPECTED_TARGETS = {
    ("CL-MIX1", "K01"): 1_000, ("CL-MIX1", "K02"): 1_000, ("CL-MIX1", "K04"): 1_000,
    ("CL-MIX1", "K08"): 1_000, ("CL-MIX1", "K12"): 1_000, ("CL-MIX1", "K16"): 10_000,
    ("OPEN-DEV", "RHO020"): 1_000, ("OPEN-DEV", "RHO040"): 2_000, ("OPEN-DEV", "RHO075"): 2_000,
    ("OPEN-DEV", "RHO092"): 2_000,
    ("CL-MIX1-3B", "K01"): 1_000, ("CL-MIX1-3B", "K02"): 1_000, ("CL-MIX1-3B", "K04"): 1_000,
    ("CL-MIX1-3B", "K08"): 1_000, ("CL-MIX1-3B", "K12"): 1_000, ("CL-MIX1-3B", "K16"): 1_000,
    ("OPEN-DEV-3B", "RHO020"): 1_500, ("OPEN-DEV-3B", "RHO040"): 2_000, ("OPEN-DEV-3B", "RHO075"): 2_000,
    ("OPEN-DEV-3B", "RHO085"): 2_000,
}


def _raw() -> dict:
    return tomllib.loads(TOPUP_TOML.read_text(encoding="utf-8"))


# ---- Task 9: contract, config, release lists ------------------------------------------------------------


def test_topup_table_is_one_train_seed_per_cell_at_the_cell_size() -> None:
    cfg = load_campaign(TOPUP_TOML)
    plan = expand_runs(cfg)
    assert {(r.stage, r.cell_id): r.completion_target for r in plan} == EXPECTED_TARGETS
    assert len(plan) == len(EXPECTED_TARGETS) == 20
    assert {(r.replicate_seed, r.split) for r in plan} == {(113, Split.TRAIN)}
    assert nc.V4_TOPUP_SEED == 113
    assert nc.MAX_TOP_UPS_PER_GATE_AND_CELL == 1
    assert cfg.resolved_contract_mode.value == "DEVELOPMENT"
    # every field other than the seed equals the DEV cell of the same id (A1 Task 9 Interfaces)
    dev = nc.v4_cell_table()
    for key, cell in nc.v4_topup_cell_table().items():
        assert cell.seed_splits == (nc.SeedSplit(113, Split.TRAIN),)
        assert replace(cell, seed_splits=dev[key].seed_splits) == dev[key]
    assert nc.v4_table_for(TOPUP) == nc.v4_topup_cell_table()


def test_topup_gates_name_every_stage_of_the_table() -> None:
    assert nc.V4_TOPUP_GATE_BY_STAGE == {
        "CL-MIX1": "R2.6", "OPEN-DEV": "C_ADM", "CL-MIX1-3B": "R2.6", "OPEN-DEV-3B": "C_ADM",
    }
    assert {stage for stage, _ in nc.v4_topup_cell_table()} == set(nc.V4_TOPUP_GATE_BY_STAGE)
    assert nc.V4_CAMPAIGNS[TOPUP] == ((113,), tuple(nc.V4_TOPUP_GATE_BY_STAGE))


def _mutate_add_seed(raw: dict) -> None:
    cell = next(c for c in raw["cells"] if c["cell_id"] == "K16" and c["stage"] == "CL-MIX1")
    cell["seed_splits"] = {"113": "TRAIN", "114": "TRAIN"}


def _mutate_selection(raw: dict) -> None:
    cell = next(c for c in raw["cells"] if c["cell_id"] == "K16" and c["stage"] == "CL-MIX1")
    cell["seed_splits"] = {"113": "SELECTION"}


def _mutate_add_selection_cell(raw: dict) -> None:
    cell = dict(next(c for c in raw["cells"] if c["cell_id"] == "K16" and c["stage"] == "CL-MIX1"))
    raw["cells"].append({**cell, "cell_id": "K16-S"})


def _mutate_target(raw: dict) -> None:
    cell = next(c for c in raw["cells"] if c["cell_id"] == "K16" and c["stage"] == "CL-MIX1")
    cell["completion_target"], cell["attempt_budget"] = 1_000, 1_100


def _mutate_root_seed(raw: dict) -> None:
    raw["seeds"] = [113, 127]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_mutate_add_seed, "seed_splits must define a non-empty subset of the configured seeds"),
        (_mutate_selection, "does not match the signed cell table"),
        (_mutate_add_selection_cell, "cell set mismatch"),
        (_mutate_target, "does not match the signed cell table"),
        (_mutate_root_seed, "seeds do not match"),
    ],
)
def test_topup_config_refusals(mutate, message: str) -> None:
    raw = _raw()
    mutate(raw)
    with pytest.raises(ValueError, match=message):
        cfg = nc._parse_config(raw)
        nc._validate_campaign(cfg)
        nc._validate_v4(cfg, tuple(expand_runs(cfg)))


def test_topup_seed_is_unused_elsewhere() -> None:
    used = {s for cid in nc.V4_CAMPAIGNS if cid != TOPUP for s in nc.V4_CAMPAIGNS[cid][0]}
    assert 113 not in used | set(nc.V4_RESERVE_SEEDS) | set(QUALIFICATION_SEEDS)


def test_topup_is_a_release_campaign_with_its_config_and_the_e3_sizes_record() -> None:
    assert TOPUP in rel.V4_RELEASE_CAMPAIGNS
    assert f"configs/{TOPUP}.toml" in rel.REQUIRED_RELEASE_SOURCE_FILES
    assert "configs/nvidia-campaign-v4-e3-final-sizes.json" in rel.REQUIRED_RELEASE_SOURCE_FILES


def test_topup_is_not_part_of_the_main_run_table() -> None:
    """Top-ups are contingent (sample-size record §6A.4: "Top-ups 0 (contingent)"): the union config is
    unchanged and V4_MAIN_RUNS does not count them."""
    main = load_campaign(CONFIGS / "nvidia-campaign-v4-main.toml")
    assert all(r.replicate_seed != 113 for r in expand_runs(main))
    assert nc.V4_MAIN_RUNS == 122


# ---- Task 10: command gates -----------------------------------------------------------------------------


def _ordered() -> list:
    return list(expand_runs(load_campaign(TOPUP_TOML)))


def _write_selection(campaign_dir: Path, cells: list[tuple[str, str, str]]) -> None:
    path = campaign_dir / cmds.TOPUP_SELECTION_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "schema": cmds.TOPUP_SELECTION_SCHEMA,
        "cells": [{"stage": s, "cell_id": c, "gate": g} for s, c, g in cells],
    }), encoding="utf-8")


def test_topup_collect_runs_only_the_selected_cells(tmp_path: Path) -> None:
    camp = tmp_path / TOPUP
    _write_selection(camp, [("CL-MIX1", "K16", "R2.6"), ("OPEN-DEV-3B", "RHO020", "C_ADM")])
    refusal, runs = cmds.v4_topup_selection(camp, _ordered(), None)
    assert refusal is None
    assert [r.run_id for r in runs] == [
        f"{TOPUP}-main7b-CL-MIX1-K16-NATURAL_EOS-seed113",
        f"{TOPUP}-external3b-OPEN-DEV-3B-RHO020-NATURAL_EOS-seed113",
    ]


def test_topup_selection_is_required(tmp_path: Path) -> None:
    refusal, runs = cmds.v4_topup_selection(tmp_path / TOPUP, _ordered(), None)
    assert refusal is not None and "TOPUP_SELECTION_MISSING" in refusal and runs == []


@pytest.mark.parametrize(
    ("cells", "reason"),
    [
        ([], "TOPUP_SELECTION_EMPTY"),
        ([("CL-MIX1", "K16", "R2.6")] * 2, "MAX_TOP_UPS_PER_GATE_AND_CELL"),
        ([("CL-MIX1", "K16-S", "R2.6")], "TOPUP_CELL_UNKNOWN"),
        ([("OPEN-DEV", "RHO092", "R2.6")], "TOPUP_GATE_MISMATCH"),
        ([("OPEN-DEV-3B", "RHO085", "R2.6")], "TOPUP_GATE_MISMATCH"),
    ],
)
def test_topup_selection_refusals(tmp_path: Path, cells, reason: str) -> None:
    camp = tmp_path / TOPUP
    _write_selection(camp, cells)
    refusal, runs = cmds.v4_topup_selection(camp, _ordered(), None)
    assert refusal is not None and reason in refusal and runs == []


def test_topup_selection_file_shape_is_checked(tmp_path: Path) -> None:
    camp = tmp_path / TOPUP
    path = camp / cmds.TOPUP_SELECTION_NAME
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema": "other", "cells": []}), encoding="utf-8")
    refusal, _ = cmds.v4_topup_selection(camp, _ordered(), None)
    assert refusal is not None and "TOPUP_SELECTION_INVALID" in refusal


def test_topup_resume_needs_the_same_selection(tmp_path: Path) -> None:
    camp = tmp_path / TOPUP
    _write_selection(camp, [("CL-MIX1", "K16", "R2.6")])
    selected = f"{TOPUP}-main7b-CL-MIX1-K16-NATURAL_EOS-seed113"
    refusal, runs = cmds.v4_topup_selection(camp, _ordered(), {selected})
    assert refusal is None and [r.run_id for r in runs] == [selected]
    refusal, runs = cmds.v4_topup_selection(camp, _ordered(), {selected, "another-run"})
    assert refusal is not None and "TOPUP_SELECTION_CHANGED" in refusal and runs == []


def test_topup_is_refused_once_final_artefacts_exist(tmp_path: Path) -> None:
    camp = tmp_path / TOPUP
    camp.mkdir()
    assert cmds.v4_topup_before_final_refusal(camp) is None
    final = tmp_path / "nvidia-campaign-v4-final"
    (final / "sealed-final" / "run-a").mkdir(parents=True)
    assert cmds.v4_topup_before_final_refusal(camp) is None  # directories alone are no artefact
    (final / "sealed-final" / "run-a" / "bundle.json").write_text("{}", encoding="utf-8")
    refusal = cmds.v4_topup_before_final_refusal(camp)
    assert refusal is not None and "TOPUP_AFTER_FINAL" in refusal


def test_topup_estimate_is_refused() -> None:
    refusal, models = cmds.v4_estimate_models(TOPUP, load_campaign(TOPUP_TOML))
    assert models is None and refusal is not None and "a top-up campaign uses the DEV calibration" in refusal


def test_topup_freeze_seats_the_two_dev_calibrations() -> None:
    """The top-up freeze holds verbatim copies of both DEV calibrations, as the FINAL freeze does."""
    cfg = load_campaign(TOPUP_TOML)
    assert cmds.v4_two_campaign_calibration(TOPUP, cfg, "DEVELOPMENT")
    assert not cmds.v4_two_campaign_calibration("nvidia-campaign-v4-dev", None, "DEVELOPMENT")


def test_topup_gates_are_wired_into_freeze_and_collect() -> None:
    freeze_src = inspect.getsource(cmds._run_freeze_cmd)
    candidate_src = inspect.getsource(cmds.prepare_candidate_main_manifest)
    collect_src = inspect.getsource(cmds._run_collect_cmd)
    assert "v4_topup_before_final_refusal" in freeze_src
    assert "v4_topup_before_final_refusal" in collect_src and "v4_topup_selection" in collect_src
    assert "is_v4_topup_campaign" in candidate_src


# ---- Task 10 through the freeze command (three-campaign fixture: DEV, DEV-3B, then the top-up) -------------


def _seated_topup(tmp_path: Path):
    from tests.v4_three_campaign_fixture import ThreeCampaigns

    camps = ThreeCampaigns(tmp_path / "three-campaigns")
    camps.build_dev()
    camps.build_dev3b()
    return camps, camps.build_topup()


def test_topup_freeze_equals_both_dev_freezes(tmp_path: Path) -> None:
    camps, topup = _seated_topup(tmp_path)
    assert camps.freeze(TOPUP) == 0
    frozen = json.loads((topup / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    for model_id, source in (("main7b", "nvidia-campaign-v4-dev"), ("external3b", "nvidia-campaign-v4-dev-3b")):
        dev = json.loads((camps.dir(source) / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
        assert frozen["capacities_rps"][model_id] == dev["capacities_rps"][model_id]
        assert frozen["capacity_provenance"][model_id]["source_campaign_id"] == source


def test_topup_freeze_is_refused_when_its_calibration_is_not_the_dev_one(tmp_path: Path) -> None:
    camps, _topup = _seated_topup(tmp_path)
    camps.calibrate(TOPUP, "main7b", config_sha256=camps.config_sha256["nvidia-campaign-v4-dev"])  # own CAP-CAL
    with pytest.raises(ValueError, match="differs from the DEV|preflight|runtime_sha256"):
        camps.candidate(TOPUP)


def test_topup_freeze_command_is_refused_once_final_artefacts_exist(tmp_path: Path, capsys) -> None:
    camps, _topup = _seated_topup(tmp_path)
    sealed = camps.dir("nvidia-campaign-v4-final") / "sealed-final" / "run-a"
    sealed.mkdir(parents=True)
    (sealed / "bundle.json").write_text("{}", encoding="utf-8")
    assert camps.freeze(TOPUP) == 2
    assert "TOPUP_AFTER_FINAL" in capsys.readouterr().err
