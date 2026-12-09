"""Lost-run order of the replacement tool (post-signature batch plan F11, item 2).

Signed record 1 of 2026-12-07 §6.1 (a): an OPEN-DEV SELECTION run lost to a client timeout is replaced with
the seeds 127, 131, 137 in that order, at most one replacement per lost run. Reviewer ruling 2026-12-09 Q35
(last paragraph): the tool sorts the lost runs in the order of DEV's run table (the DEV config's
``expand_runs`` order), not in the order the operator types them; if more than three runs are lost, the
first three in that order are replaced and the rest are reported as not replaced.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1 import nvidia_contract as nc
from paper1.nvidia_contract import expand_runs, load_campaign
from tests.test_nvidia_v4_replacement import TIMEOUT, _dev_ledger, _lost, _repl

ROOT = Path(__file__).resolve().parents[1]
DEV = "nvidia-campaign-v4-dev"
REPL = nc.V4_REPLACEMENT_CAMPAIGN_ID


def _table_index() -> dict[str, int]:
    return {r.run_id: k for k, r in enumerate(expand_runs(load_campaign(ROOT / "configs" / f"{DEV}.toml")))}


def _selection(root: Path) -> list[dict]:
    body = json.loads((root / REPL / cmds.REPLACEMENT_SELECTION_NAME).read_text(encoding="utf-8"))
    return body["replacements"]


def test_lost_runs_follow_the_dev_run_table_order(tmp_path: Path) -> None:
    lost = [_lost("RHO092", 79), _lost("RHO075", 61), _lost("RHO040", 47)]  # typed in reverse table order
    _dev_ledger(tmp_path, dict.fromkeys(lost, TIMEOUT))
    dev_runs = cmds._dev_ledger_runs(tmp_path)
    ordered = cmds.lost_runs_in_dev_table_order(dev_runs)
    index = _table_index()
    assert ordered == sorted(lost, key=index.__getitem__)
    assert ordered == [_lost("RHO040", 47), _lost("RHO075", 61), _lost("RHO092", 79)]
    named = [cmds.name_next_replacement(tmp_path) for _ in range(3)]
    assert [(e["lost_run_id"], e["seed"]) for e in named] == [
        (_lost("RHO040", 47), 127), (_lost("RHO075", 61), 131), (_lost("RHO092", 79), 137)]
    assert [e["replacement_run_id"] for e in _selection(tmp_path)] == [
        _repl("RHO040", 127), _repl("RHO075", 131), _repl("RHO092", 137)]


def test_within_a_cell_the_seed_order_of_the_table_decides(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 79): TIMEOUT, _lost("RHO075", 47): TIMEOUT})
    first = cmds.name_next_replacement(tmp_path)
    second = cmds.name_next_replacement(tmp_path)
    assert (first["lost_run_id"], first["seed"]) == (_lost("RHO075", 47), 127)
    assert (second["lost_run_id"], second["seed"]) == (_lost("RHO075", 79), 131)


def test_operator_input_out_of_table_order_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 47): TIMEOUT})
    with pytest.raises(ValueError, match=r"REPLACEMENT_ORDER: .*RHO040-NATURAL_EOS-seed47"):
        cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))
    assert not (tmp_path / REPL / cmds.REPLACEMENT_SELECTION_NAME).exists()
    # naming the run the table puts first is accepted, and the typed id must then be the next one
    assert cmds.name_next_replacement(tmp_path, _lost("RHO040", 47))["seed"] == 127
    assert cmds.name_next_replacement(tmp_path, _lost("RHO075", 61))["seed"] == 131


def test_more_than_three_lost_runs_first_three_replaced_rest_reported(tmp_path: Path) -> None:
    lost = [_lost("RHO092", 79), _lost("RHO040", 61), _lost("RHO092", 47), _lost("RHO075", 79), _lost("RHO040", 47)]
    _dev_ledger(tmp_path, dict.fromkeys(lost, TIMEOUT))
    index = _table_index()
    in_order = sorted(lost, key=index.__getitem__)
    replaced, not_replaced = in_order[:3], in_order[3:]
    assert replaced == [_lost("RHO040", 47), _lost("RHO040", 61), _lost("RHO075", 79)]
    with pytest.raises(ValueError, match="REPLACEMENT_NOT_REPLACED"):
        cmds.name_next_replacement(tmp_path, not_replaced[0])
    named = [cmds.name_next_replacement(tmp_path) for _ in range(3)]
    assert [e["lost_run_id"] for e in named] == replaced and [e["seed"] for e in named] == [127, 131, 137]
    with pytest.raises(ValueError, match="REPLACEMENT_SEEDS_EXHAUSTED"):
        cmds.name_next_replacement(tmp_path)
    with pytest.raises(ValueError, match="REPLACEMENT_NOT_REPLACED"):
        cmds.name_next_replacement(tmp_path, not_replaced[1])
    report = cmds.v4_replacement_report(tmp_path)
    assert [e["lost_run_id"] for e in report["replacements"]] == replaced
    assert [e["lost_run_id"] for e in report["not_replaced"]] == not_replaced
    assert all(e["reason"] == cmds.REPLACEMENT_NOT_REPLACED_REASON for e in report["not_replaced"])
    assert report["lost_runs_in_dev_table_order"] == in_order


def test_report_has_an_empty_not_replaced_list_with_three_or_fewer_losses(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT})
    cmds.name_next_replacement(tmp_path)
    report = cmds.v4_replacement_report(tmp_path)
    assert report["not_replaced"] == [] and report["lost_runs_in_dev_table_order"] == [_lost("RHO075", 61)]


def test_nothing_to_name_without_a_replaceable_loss(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {})
    with pytest.raises(ValueError, match="REPLACEMENT_NOTHING_TO_NAME"):
        cmds.name_next_replacement(tmp_path)


def _entry(cell: str, lost_seed: int, seed: int) -> dict:
    return {"lost_run_id": _lost(cell, lost_seed), "lost_reason": "CLIENT_TIMEOUT_CONFIRMED_STOP",
            "stage": "OPEN-DEV", "cell_id": cell, "seed": seed, "replacement_run_id": _repl(cell, seed)}


def _write_selection(campaign_dir: Path, entries: list[dict]) -> None:
    path = campaign_dir / cmds.REPLACEMENT_SELECTION_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema": cmds.REPLACEMENT_SELECTION_SCHEMA, "replacements": entries}),
                    encoding="utf-8")


def _ordered() -> list:
    return list(expand_runs(load_campaign(ROOT / "configs" / f"{REPL}.toml")))


def test_collect_refuses_a_hand_written_selection_out_of_table_order(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 47): TIMEOUT})
    _write_selection(tmp_path / REPL, [_entry("RHO075", 61, 127), _entry("RHO040", 47, 131)])
    refusal, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), None)
    assert refusal is not None and "REPLACEMENT_ORDER" in refusal and runs == []


def test_collect_refuses_a_selection_that_leaves_one_of_the_first_three_unnamed(tmp_path: Path) -> None:
    _dev_ledger(tmp_path, {_lost("RHO075", 61): TIMEOUT, _lost("RHO040", 47): TIMEOUT})
    _write_selection(tmp_path / REPL, [_entry("RHO040", 47, 127)])
    refusal, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), None)
    assert refusal is not None and "REPLACEMENT_SELECTION_INCOMPLETE" in refusal and runs == []
    _write_selection(tmp_path / REPL, [_entry("RHO040", 47, 127), _entry("RHO075", 61, 131)])
    refusal, runs = cmds.v4_replacement_selection(tmp_path / REPL, _ordered(), None)
    assert refusal is None and sorted(r.run_id for r in runs) == sorted([_repl("RHO040", 127), _repl("RHO075", 131)])


def test_cli_lost_run_is_optional() -> None:
    import importlib.util

    script = ROOT / "environment" / "nvidia" / "prepare-operator-inputs.py"
    spec = importlib.util.spec_from_file_location("poi_f11", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    args = mod.build_parser().parse_args(["name-replacement", "--root", "/r"])
    assert args.mode == "name-replacement" and args.lost_run is None
