"""Reviewer round-19 ruling item 66 (Category A), point 3: end-to-end to evaluate with a lost K01 run.

DR-1 H1b names its data (TRAIN CL-MIX1 K01, seeds 11 and 29; rule Q41 does not apply). One K01 run is lost (PARTIAL,
no run-limits L5 rerun still due): ``h1b_scv1`` writes a NOT_EVALUATED report naming the run (point 1); ``freeze``
accepts it through ``--pre-final-gate`` and writes no prediction (point 2); the FINAL evaluation reports H1b
NOT_EVALUATED with that reason (point 2). Before this fix ``h1b_scv1`` raised and the freeze had no report to read.

Synthetic DEV tree (``v4_dev_tree_fixture``) and FINAL fixture bundles only; no FINAL or sealed-final data.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import analysis.main.service_model as sm
from analysis.adapter.common import run_plans
from analysis.adapter.model_rows import model_rows_v4
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import h1b_scv1, wp5_contract
from tests.analysis.test_pipeline_v4_evaluate import (
    FINAL_CONFIG,
    SEALED,
    _final_bundle,
    _fixture_runs,
    _hashes,
)
from tests.analysis.test_pipeline_v4_freeze import _contract
from tests.analysis.test_pipeline_v4_g5 import _add_selection_schedules
from tests.analysis.v4_dev_tree_fixture import build_dev_tree
from tests.analysis.v4_wp5_contract_fixture import add_wp5_dev_records

LOST = "nvidia-campaign-v4-dev-main7b-CL-MIX1-K01-NATURAL_EOS-seed29"


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    root = tmp_path_factory.mktemp("h1b-lost")
    tree = build_dev_tree(root / "tree")
    _add_selection_schedules(tree)
    recorded = add_wp5_dev_records(tree.campaign)
    ledger_path = tree.campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["runs"][LOST]["status"] == "COMPLETE"
    ledger["runs"][LOST].update(status="PARTIAL", reason="BUDGET_CEILING_EXCEEDED")  # lost; no L5 rerun is due
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

    report = root / "h1b-scv1.json"
    code_h1b = h1b_scv1.main(["--campaign-dir", str(tree.campaign), "--asset-root", str(tree.assets),
                              "--out", str(report)])
    code_fit = pv4.main(["fit-dev", "--campaign-dir", str(tree.campaign), "--asset-root", str(tree.assets),
                         "--config", str(tree.config), "--model-id", "main7b", "--out", str(root / "fit")])
    fit_out = json.loads((root / "fit" / pv4.CLI_RUN_FILE).read_text())
    fit = pv4.load_dev_fit(root / "fit" / pv4.DEV_FIT_FILE, expected_sha256=fit_out["dev_fit_sha256"])
    contract = _contract(fit)
    contract["calibration_provenance"].update(recorded)
    contract["contract_sha256"] = wp5_contract.compute_contract_sha256(contract)
    (root / "contract.json").write_text(json.dumps(contract), encoding="utf-8")
    final_plans = run_plans(FINAL_CONFIG)
    bundles = [_final_bundle(rid, final_plans[rid], fit.deadlines_s)
               for rid in _fixture_runs(final_plans, "main7b", ("E3", "E6"))]
    hashes = root / "final-schedule-hashes.json"
    hashes.write_text(json.dumps({"final_schedule_sha256_by_run": _hashes(final_plans, "main7b", bundles),
                                  "splits": ["FINAL"]}), encoding="utf-8")
    code_freeze = pv4.main([
        "freeze", "--dev-fit", str(root / "fit" / pv4.DEV_FIT_FILE), "--dev-fit-sha256", fit_out["dev_fit_sha256"],
        "--wp5-contract", str(root / "contract.json"), "--campaign-dir", str(tree.campaign),
        "--asset-root", str(tree.assets), "--config", str(tree.config), "--final-config", str(FINAL_CONFIG),
        "--final-schedule-hashes", str(hashes), "--sealed-final-inventory-sha256", SEALED,
        "--pre-final-gate", str(report), "--out", str(root / "freeze")])
    run = json.loads((root / "freeze" / pv4.CLI_RUN_FILE).read_text()) if code_freeze == 0 else {}
    return SimpleNamespace(root=root, tree=tree, report=report, code_h1b=code_h1b, code_fit=code_fit,
                           code_freeze=code_freeze, run=run, bundles=bundles)


def test_h1b_writes_not_evaluated_naming_the_lost_run(chain):
    assert chain.code_h1b == 0
    body = json.loads(chain.report.read_text(encoding="utf-8"))
    assert body["status"] == "NOT_EVALUATED" and LOST in body["reason"]
    assert [e["run_id"] for e in body["lost_runs"]] == [LOST]
    assert "direction" not in body and "scv1" not in body and "ci95" not in body


def test_freeze_accepts_the_report_and_writes_no_prediction(chain):
    assert chain.code_fit == 0 and chain.code_freeze == 0
    mf = chain.run["model_freeze"]
    man, _ = sm.load_frozen_model_bundle(Path(mf["manifest_path"]), Path(mf["receipt_path"]),
                                         expected_receipt_sha256=mf["receipt_sha256"])
    block = pv4.v4_block(man)["h1b"]
    assert block["status"] == "NOT_EVALUATED" and LOST in block["reason"]
    assert "direction" not in block and "ci95" not in block
    assert chain.run["h1b_report_file_sha256"] == block["source_file_sha256"]


def test_evaluate_reports_h1b_not_evaluated_with_the_reason(chain):
    mf = chain.run["model_freeze"]
    man, _ = sm.load_frozen_model_bundle(Path(mf["manifest_path"]), Path(mf["receipt_path"]),
                                         expected_receipt_sha256=mf["receipt_sha256"])
    receipt = sm.read_verified_freeze_receipt(Path(mf["receipt_path"]), expected_receipt_sha256=mf["receipt_sha256"])
    rows, _ = model_rows_v4(chain.tree.campaign, chain.tree.assets, splits=["TRAIN", "SELECTION"],
                            plans=run_plans(chain.tree.config))
    dev = pv4.dev_row_sets(rows, model_id="main7b", require_selection=True)
    rep = pv4.evaluate_final_v4(man, chain.bundles, expected_manifest_sha256=man.manifest_sha256,
                                freeze_receipt=receipt, emp_pmf=pv4.fit_emp_pmf_from_dev(dev),
                                emp_pmf_record=pv4.read_emp_pmf_record(Path(mf["manifest_path"]).parent))
    h1b = rep["comparisons"]["H1b"]
    assert h1b["status"] == "NOT_EVALUATED" and h1b["predicted_direction"] is None
    assert LOST in h1b["reason"] and h1b["reason"].startswith("H1b not evaluated before FINAL")


def test_freeze_refuses_a_status_report_that_is_not_a_clean_not_evaluated(chain, tmp_path):
    body = json.loads(chain.report.read_text(encoding="utf-8"))
    fit = SimpleNamespace(provenance={"ledger_sha256": body["ledger_sha256"]})
    for bad in ({**body, "status": "RECORDED"}, {**body, "direction": h1b_scv1.OVER},
                {**body, "lost_runs": []}, {**body, "reason": ""}):
        path = tmp_path / "bad.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ValueError, match="NOT_EVALUATED"):
            pv4._h1b_of(path, fit)
