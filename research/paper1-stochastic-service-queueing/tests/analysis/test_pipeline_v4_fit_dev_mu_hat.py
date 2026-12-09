"""Batch plan (iii), small fix before R2 (reviewer ruling 2026-12-08 Q33 (f), intent "before the FINAL block"):
``pipeline_v4 fit-dev`` prints the same ``MU_HAT_USED_HAS_NULL`` WARNING as ``freeze`` and records the check in
its run record. mu-hat is known at fit-dev, before FINAL collect; the freeze needs the sealed-FINAL inventory
digest and so comes after FINAL collect. Reported, not refused (the decision is the researcher's).

Synthetic DEV trees (``v4_dev_tree_fixture``) only; nothing under ``sealed-final/`` is read.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import analysis.main.service_model as sm
from analysis.main import pipeline_v4 as pv4
from tests.analysis.test_pipeline_v4_cli import FINAL_CONFIG, SEALED, _final_hashes_file, _run
from tests.analysis.v4_dev_tree_fixture import build_dev_tree


def _levels(values):
    return {"estimate": {"status": "QUALIFIED", "levels": [{"used": v} for v in values]}}


def test_mu_hat_check_of_fit_reads_the_values_the_freeze_freezes():
    complete = pv4.mu_hat_check_of_fit(SimpleNamespace(mu_hat=_levels([2.0] * pv4.MU_HAT_K)))
    assert complete["status"] == "COMPLETE" and complete["null_levels_c"] == []
    assert complete["mu_hat_status"] == "QUALIFIED"
    one_null = pv4.mu_hat_check_of_fit(SimpleNamespace(mu_hat=_levels([2.0] * (pv4.MU_HAT_K - 1) + [None])))
    assert one_null["status"] == pv4.MU_HAT_USED_HAS_NULL and one_null["null_levels_c"] == [pv4.MU_HAT_K]
    no_estimate = pv4.mu_hat_check_of_fit(SimpleNamespace(mu_hat={"status": "NOT_QUALIFIED"}))
    assert no_estimate["null_levels_c"] == list(range(1, pv4.MU_HAT_K + 1))
    assert no_estimate["mu_hat_status"] == "NOT_QUALIFIED"
    assert pv4.mu_hat_used_of_fit(SimpleNamespace(mu_hat=_levels([2] * pv4.MU_HAT_K))) == [2.0] * pv4.MU_HAT_K


def test_fit_dev_warns_and_records_the_check_the_freeze_records(tmp_path, capsys, monkeypatch):
    tree = build_dev_tree(tmp_path / "t")
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 1.0})  # fast: no kernel
    code, text = _run(["fit-dev", "--campaign-dir", tree.campaign, "--asset-root", tree.assets, "--config", tree.config,
                       "--model-id", "main7b", "--out", tmp_path / "fit"], capsys)
    assert code == 0
    assert f"WARNING: {pv4.MU_HAT_USED_HAS_NULL}: main7b" in text and "Q33 (f)" in text
    fit_run = json.loads((tmp_path / "fit" / pv4.CLI_RUN_FILE).read_text())
    check = fit_run["mu_hat_check"]
    assert check["status"] == pv4.MU_HAT_USED_HAS_NULL
    assert check["null_levels_c"] == list(range(1, pv4.MU_HAT_K + 1))
    assert '"mu_hat_check": "MU_HAT_USED_HAS_NULL"' in text  # the printed summary names it too
    # the freeze, later, records the same check from the frozen block
    (tmp_path / "c.json").write_text(json.dumps({"status": "UNSUPPORTED", "reason": "no eligible kernel"}))
    code, text = _run(["freeze", "--dev-fit", tmp_path / "fit" / pv4.DEV_FIT_FILE, "--dev-fit-sha256",
                       fit_run["dev_fit_sha256"], "--wp5-contract", tmp_path / "c.json", "--campaign-dir", tree.campaign,
                       "--asset-root", tree.assets, "--config", tree.config, "--final-config", FINAL_CONFIG,
                       "--final-schedule-hashes", _final_hashes_file(tmp_path / "h.json"),
                       "--sealed-final-inventory-sha256", SEALED, "--out", tmp_path / "freeze"], capsys)
    assert code == 0
    freeze_run = json.loads((tmp_path / "freeze" / pv4.CLI_RUN_FILE).read_text())
    assert freeze_run["mu_hat_check"] == check


def test_fit_dev_prints_no_warning_when_mu_hat_is_complete(tmp_path, capsys, monkeypatch):
    tree = build_dev_tree(tmp_path / "t")
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 1.0})
    real = pv4._mu_hat_of_model

    def complete(campaign_dir, asset_root, model_id):
        out = dict(real(campaign_dir, asset_root, model_id))
        out["estimate"] = {"status": "QUALIFIED", "levels": [{"used": 1.0 + c} for c in range(pv4.MU_HAT_K)]}
        return out

    monkeypatch.setattr(pv4, "_mu_hat_of_model", complete)
    code, text = _run(["fit-dev", "--campaign-dir", tree.campaign, "--asset-root", tree.assets, "--config", tree.config,
                       "--model-id", "main7b", "--out", tmp_path / "fit"], capsys)
    assert code == 0
    assert "WARNING" not in text
    assert json.loads((tmp_path / "fit" / pv4.CLI_RUN_FILE).read_text())["mu_hat_check"]["status"] == "COMPLETE"


def test_operator_sections_stop_at_the_7b_fit_dev_before_the_final_block():
    from pathlib import Path

    doc = (Path(__file__).resolve().parents[2] / "docs" / "plans"
           / "2026-12-09-paper1-main-rental-operator-sections-plan.md").read_text(encoding="utf-8")
    section = doc[doc.index("### C.1 Stop-and-ask"):doc.index("## D. Rehearsal")]
    heading = section.splitlines()[0]
    assert "`fit-dev`" in heading and "before the FINAL block" in heading
    assert "stop before the FINAL block" in section
    # the fit-dev command comes before the freeze command in the section
    assert section.index("pipeline_v4 fit-dev --model-id main7b") < section.index("pipeline_v4 freeze ")
