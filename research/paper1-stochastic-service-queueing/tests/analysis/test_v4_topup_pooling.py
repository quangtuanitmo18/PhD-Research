"""Top-up TRAIN runs reach the gates and fits they were collected for (reviewer ruling 2026-12-09 Q41, Category A;
DR-4 §5 "one more TRAIN seed", "Each top-up is reported"; signed clarification note of 2026-12-08 lines 2 and 7).

Point 1: COMPLETE runs of a self-qualified top-up campaign (seed 113, TRAIN) join the model's TRAIN rows in the
coverage gates, G3 support, mu-hat(c), the kernel fit, the length/hazard fit, empPMF and train_rho; never SELECTION;
PARTIAL never used; a campaign that did not self-qualify is refused with a named reason. Point 2: support and fit use
one row set. Point 3: each gate before and after, the top-up runs with gate and cell, the ledger digest in the DevFit
provenance. Point 4: the reproducer (a coverage gate fails on DEV and passes with the top-up rows). Point 5: 3B.
Point 6: without a top-up nothing changes. Synthetic trees (``v4_dev_tree_fixture``, ``v4_topup_tree_fixture``);
no FINAL data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import coverage_gates_v4 as cg
from analysis.preregistered import wp5_gates as wg
from tests.analysis.v4_dev_tree_fixture import build_dev_tree
from tests.analysis.v4_topup_tree_fixture import (
    TOPUP_CONFIG,
    build_topup_campaign,
    start_report_path,
    topup_id,
    write_start_report,
)

RHO092 = ("OPEN-DEV", "RHO092")
WINNER = "lognormal"  # a base kernel: fit stages CL-MIX1 + OPEN-DEV (WP5 F3)


def _gate(report, name):
    return next(g for g in report["gates"] if g["gate"] == name)


@pytest.fixture(scope="module")
def cov(tmp_path_factory):
    """DEV OPEN-DEV TRAIN runs admit in bursts of K: 80 rows at every C_adm level from 7 to 16 (C_ADM gate fails);
    one RHO092 top-up run with 20 rows per level lifts every level to >= 100."""
    root = tmp_path_factory.mktemp("cov")
    tree = build_dev_tree(root / "tree", n_req=160, burst_open_dev=True)
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092], n_req=320, burst=True)
    return tree, top


# ---- point 4: the reproducer (red before Q41: no analysis entry read the top-up campaign) --------------------------


def test_reproducer_the_c_adm_gate_fails_on_dev_and_passes_with_the_top_up_rows(cov):
    tree, top = cov
    dev = cg.build_coverage_report(tree.campaign, tree.assets)
    assert _gate(dev, "C_ADM_LEVELS")["passed"] is False
    assert _gate(dev, "C_ADM_LEVELS")["failing"] == list(range(4, 17))
    pooled = cg.build_coverage_report(tree.campaign, tree.assets, topup_campaign_dir=top)
    assert _gate(pooled, "C_ADM_LEVELS")["passed"] is True
    assert min(_gate(pooled, "C_ADM_LEVELS")["counts"].values()) >= 100


def test_coverage_report_lists_each_gate_before_and_after_and_the_top_up_runs(cov):
    tree, top = cov
    dev = cg.build_coverage_report(tree.campaign, tree.assets)
    pooled = cg.build_coverage_report(tree.campaign, tree.assets, topup_campaign_dir=top)
    block = pooled[pv4.TOPUP_KEY]
    assert block["before_topup"]["gates"] == dev["gates"] and block["before_topup"]["rows_used"] == dev["rows_used"]
    assert block["before_topup"]["all_passed"] == dev["all_passed"]
    change = next(c for c in block["gate_changes"] if c["gate"] == "C_ADM_LEVELS")
    assert change["passed_before_topup"] is False and change["passed_after_topup"] is True
    assert block["runs"] == [{"run_id": topup_id(*RHO092), "gate": "C_ADM", "stage": "OPEN-DEV", "cell_id": "RHO092",
                              "ledger_status": "COMPLETE", "ledger_reason": None, "used": True, "pooled": True}]
    assert block["run_ids_pooled"] == [topup_id(*RHO092)]
    assert block["ledger_sha256"] == _sha(top / "manifest" / "campaign-ledger.json")
    assert pooled["rows_used"] == dev["rows_used"] + block["rows_used_topup"] and block["rows_used_topup"] == 320
    assert pooled["ledger_sha256"] == dev["ledger_sha256"]  # the DEV ledger stays the report's ledger


def test_without_a_top_up_the_coverage_report_is_unchanged(cov):
    tree, _top = cov
    report = cg.build_coverage_report(tree.campaign, tree.assets)
    assert pv4.TOPUP_KEY not in report
    assert report == cg.build_coverage_report(tree.campaign, tree.assets, topup_campaign_dir=None)


def test_g3_support_counts_the_top_up_rows_and_reports_before_and_after(cov):
    tree, top = cov
    dev = wg.dev_wp5_inputs(tree.campaign, tree.assets, winning_family=WINNER)
    pooled = wg.dev_wp5_inputs(tree.campaign, tree.assets, winning_family=WINNER, topup_campaign_dir=top)
    assert dev["g3_support"]["max_supported_c_adm"] == 3
    support = pooled["g3_support"]
    assert support["max_supported_c_adm"] == 16
    assert support[pv4.TOPUP_KEY]["before_topup"] == {"max_supported_c_adm": 3, "counts": dev["g3_support"]["counts"]}
    assert support[pv4.TOPUP_KEY]["run_ids_pooled"] == [topup_id(*RHO092)]
    assert {k: v for k, v in support.items() if k not in ("max_supported_c_adm", "counts", pv4.TOPUP_KEY)} == {
        k: v for k, v in dev["g3_support"].items() if k not in ("max_supported_c_adm", "counts")}
    # 3B: the selection names no 3B cell, so nothing is pooled for 3B and its block says so
    assert pooled["g3_support_external3b"][pv4.TOPUP_KEY]["run_ids_pooled"] == []
    assert pooled["g3_support_external3b"]["max_supported_c_adm"] == dev["g3_support_external3b"]["max_supported_c_adm"]


def test_g3_support_without_a_top_up_is_unchanged(cov):
    tree, _top = cov
    dev = wg.dev_wp5_inputs(tree.campaign, tree.assets, winning_family=WINNER)
    assert pv4.TOPUP_KEY not in dev["g3_support"] and pv4.TOPUP_KEY not in dev["g3_support_external3b"]


def test_coverage_cli_takes_the_top_up_dir(cov, tmp_path, capsys):
    tree, top = cov
    out = tmp_path / "cov.json"
    code = cg.main(["--campaign-dir", str(tree.campaign), "--asset-root", str(tree.assets), "--out", str(out),
                    "--topup-campaign-dir", str(top)])
    assert code == 1  # the fixture's prompt and hazard gates still fail (few prompts); C_ADM passes
    body = json.loads(out.read_text())
    assert _gate(body, "C_ADM_LEVELS")["passed"] is True and body[pv4.TOPUP_KEY]["run_ids_pooled"]
    assert "C_ADM_LEVELS" not in json.loads(capsys.readouterr().out)["failing_gates"]


# ---- point 1: the shared eligibility check ----------------------------------------------------------------------


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def small(tmp_path):
    tree = build_dev_tree(tmp_path / "tree")
    return tree, tmp_path


def test_a_top_up_without_its_start_check_is_refused(small):
    tree, root = small
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092])
    start_report_path(top, "main7b").unlink()
    with pytest.raises(ValueError, match="TOPUP_NOT_SELF_QUALIFIED"):
        pv4.topup_eligibility_v4(top, "main7b")
    with pytest.raises(ValueError, match="TOPUP_NOT_SELF_QUALIFIED"):
        cg.build_coverage_report(tree.campaign, tree.assets, topup_campaign_dir=top)


def test_a_top_up_whose_start_check_stopped_it_is_refused_with_the_note_line_7_reason(small):
    tree, root = small
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092], may_start={"main7b": False})
    with pytest.raises(ValueError, match="TOPUP_NOT_SELF_QUALIFIED.*topup_collect_may_start = False.*gates stay failed"):
        pv4.topup_eligibility_v4(top, "main7b")


def test_a_start_check_naming_other_gates_is_refused(small):
    tree, root = small
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092])
    write_start_report(top, "main7b", [("OPEN-DEV", "RHO075")])
    with pytest.raises(ValueError, match="TOPUP_NOT_SELF_QUALIFIED.*other gates"):
        pv4.topup_eligibility_v4(top, "main7b")


def test_a_complete_run_of_an_unselected_cell_is_refused(small):
    tree, root = small
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092, ("OPEN-DEV", "RHO075")], selection=[RHO092])
    with pytest.raises(ValueError, match="TOPUP_RUN_NOT_SELECTED"):
        pv4.topup_eligibility_v4(top, "main7b")


def test_a_partial_top_up_run_is_listed_and_never_used(small):
    tree, root = small
    rid = topup_id(*RHO092)
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092],
                               statuses={rid: ("PARTIAL", "CLIENT_TIMEOUT_CONFIRMED_STOP")})
    loaded, block = pv4.topup_loaded_v4(top, tree.assets, "main7b")
    assert loaded.rows == [] and block["run_ids_pooled"] == []
    assert block["runs"][0]["ledger_status"] == "PARTIAL" and block["runs"][0]["used"] is False
    rows, block2 = pv4.topup_rows_v4(top, TOPUP_CONFIG, tree.assets, "main7b")
    assert rows == [] and block2["run_ids_pooled"] == []


def test_a_selection_that_breaks_the_pod_rules_is_refused(small):
    tree, root = small
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092])
    path = top / "manifest" / "topup-selection.json"
    body = json.loads(path.read_text())
    body["cells"][0]["gate"] = "R2.6"
    path.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="TOPUP_GATE_MISMATCH"):
        pv4.topup_eligibility_v4(top, "main7b")
    path.write_text(json.dumps({**body, "cells": [{**body["cells"][0], "gate": "C_ADM"}] * 2}))
    with pytest.raises(ValueError, match="MAX_TOP_UPS_PER_GATE_AND_CELL"):
        pv4.topup_eligibility_v4(top, "main7b")
    path.unlink()
    with pytest.raises(ValueError, match="TOPUP_SELECTION_MISSING"):
        pv4.topup_eligibility_v4(top, "main7b")


def test_another_campaign_is_not_a_top_up(small):
    tree, _root = small
    with pytest.raises(ValueError, match="TOPUP_NOT_THE_TOPUP_CAMPAIGN"):
        pv4.topup_eligibility_v4(tree.campaign, "main7b")


def test_a_model_without_selected_cells_pools_nothing_and_needs_no_start_check(small):
    tree, root = small
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092])
    block = pv4.topup_eligibility_v4(top, "external3b")
    assert block["cells"] == [] and block["runs"] == [] and block["start_check_sha256"] is None


def test_the_local_names_equal_the_pod_side_names():
    from paper1 import nvidia_capacity_qualification as cq
    from paper1 import nvidia_commands as nc

    assert pv4.TOPUP_SELECTION_FILE == nc.TOPUP_SELECTION_NAME
    assert pv4.TOPUP_SELECTION_SCHEMA == nc.TOPUP_SELECTION_SCHEMA
    assert pv4.TOPUP_START_CHECK_SCHEMA == cq.TOPUP_START_REPORT_SCHEMA
    assert pv4.TOPUP_START_CHECK_FILE.format(model="main7b") == (
        "qualification/" + cq.start_check_report_name("TOPUP", "main7b"))


def test_the_expected_top_up_run_ids_are_the_configs():
    from analysis.adapter.common import run_plans
    from paper1.nvidia_contract import v4_topup_cell_table

    plans = run_plans(TOPUP_CONFIG)
    built = {topup_id(stage, cell) for stage, cell in v4_topup_cell_table()}
    assert built == set(plans)
