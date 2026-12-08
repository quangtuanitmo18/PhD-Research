"""F7: the rho_nom range check of a ``_rho`` kernel (reviewer ruling 2026-12-08 (third) Q31, clamp check).

A ``_rho`` candidate whose fit rows' rho_nom [min, max] differs from the signed per-model interval
``RHO_NOM_CLAMP_BY_MODEL`` (record 1 of 2026-12-07 §5b) is excluded with a reason instead of crashing
the freeze, and this never blocks freezing and scoring L1 and L1-const of that model:
- 7B: ``select_service_family_v4`` excludes the candidate (``EXCLUDED_RHO_NOM_RANGE`` with the reason);
  selection runs on the other candidates; with none eligible the F6 no-kernel freeze applies.
- 3B (no SELECTION, DR-4): the carried ``_rho`` family refitted on OPEN-DEV-3B TRAIN rows that do not
  span the signed interval gives no 3B kernel: 3B M3 is UNSUPPORTED with the reason; the 3B length
  model, B0 and L1 inputs are frozen and E5 L1 is scored (CALIBRATED).
A6's ``gamma_rho_identified`` flag is kept as a defence. Synthetic DEV trees and fixture digests only;
no FINAL or sealed-final data.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.adapter import model_rows as mr
from analysis.adapter.common import run_plans
from analysis.main import pipeline_v4 as pv4
from analysis.main.length_model import v4_contract
from tests.analysis.test_pipeline_v4_evaluate import _final_bundle, _fixture_runs, _with_mu
from tests.analysis.test_pipeline_v4_evaluate import _hashes as _final_hashes
from tests.analysis.test_pipeline_v4_freeze import _contract, _hashes
from tests.analysis.test_v4_feature_sets import SIX, _rho_selection_data
from tests.analysis.v4_dev_tree_fixture import build_dev_tree

FINAL_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "nvidia-campaign-v4-final.toml"
RHO = tuple(f for f in SIX if f.endswith("_rho"))


def test_7b_rho_candidates_outside_the_signed_range_are_excluded_not_crashed():
    train_kernel, train_rho, sel = _rho_selection_data()
    short = [r for r in train_rho if r["rho_target"] != 0.20]  # [0.40, 0.92], not the signed (0.20, 0.92)
    report, rec = sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=short,
                                              contract=v4_contract())
    for fam in RHO:
        assert rec["kernel_status"][fam] == sm.EXCLUDED_RHO_NOM_RANGE
        assert "rho_nom" in rec["candidate_failures"][fam] and "Q31" in rec["candidate_failures"][fam]
        assert fam not in rec["checks"]
    # selection goes on over the other candidates (here none is mean-preserving: step 3, the F6 path)
    assert report is None or not report.winning_family.endswith("_rho")
    assert set(rec["checks"]) == {f for f in SIX if not f.endswith("_rho")}
    assert rec["rho_nom_range_check"] == {"model_id": "main7b", "signed": [0.20, 0.92], "observed": [0.40, 0.92],
                                          "excluded": list(RHO)}
    # on the signed range nothing is excluded (the check is a no-op on the signed design)
    _report, ok = sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=train_rho,
                                              contract=v4_contract())
    assert not any(v == sm.EXCLUDED_RHO_NOM_RANGE for v in ok["kernel_status"].values())
    assert ok["rho_nom_range_check"]["excluded"] == []


@pytest.fixture(scope="module")
def tree7b(tmp_path_factory):
    return build_dev_tree(tmp_path_factory.mktemp("rr7b"))


def _drop_load(monkeypatch, target: str, load: float) -> None:
    real = pv4.dev_row_sets

    def filtered(rows, **kw):
        dev = real(rows, **kw)
        if dev.model_id != target:
            return dev
        return pv4.DevRows(**{**dev.__dict__, "train_rho": tuple(r for r in dev.train_rho
                                                                if r["rho_target"] != load)})

    monkeypatch.setattr(pv4, "dev_row_sets", filtered)


def test_7b_excluded_rho_candidates_never_block_the_l1_freeze(tree7b, monkeypatch):
    _drop_load(monkeypatch, "main7b", 0.20)
    fit = pv4.fit_dev_v4(tree7b.campaign, tree7b.assets, tree7b.config)
    status = fit.mean_preservation["kernel_status"]
    assert all(status[f] == sm.EXCLUDED_RHO_NOM_RANGE for f in RHO)
    final_plans = run_plans(FINAL_CONFIG)
    kw = {"final_schedule_hashes": _hashes(final_plans), "final_plans": final_plans, "h1b": None}
    q1 = {"status": "UNSUPPORTED", "reason": "fixture"}
    man = pv4.freeze_v4(fit, q1_state_contract=q1, **kw)  # a non-rho winner, or no kernel (F6): never refused
    b = pv4.v4_block(man)
    assert len(b["mu_hat_used"]) == pv4.MU_HAT_K and b["d0_s"] == fit.d0_s
    assert man.freeze_context.evaluation_policy["deadlines_s"] == list(fit.deadlines_s)
    assert b["lambda_cap_rps"] == fit.lambda_cap_rps
    assert man.service_model is None or not man.winning_family.endswith("_rho")


@pytest.fixture(scope="module")
def parent7b(tree7b):
    fit = pv4.fit_dev_v4(tree7b.campaign, tree7b.assets, tree7b.config)
    assert fit.selection_report.winning_family.endswith("_rho")  # the fixture's law has a ln rho effect
    rows, _ = mr.model_rows_v4(tree7b.campaign, tree7b.assets, splits=["TRAIN", "SELECTION"],
                               plans=run_plans(tree7b.config))
    dev = pv4.dev_row_sets(rows, model_id="main7b", require_selection=True)
    final_plans = run_plans(FINAL_CONFIG)
    return pv4.freeze_v4(fit, q1_state_contract=_contract(fit), final_schedule_hashes=_hashes(final_plans),
                         final_plans=final_plans, h1b=None, train_rho_rows=list(dev.train_rho)), final_plans


def test_3b_rho_refit_outside_the_signed_range_gives_no_3b_m3_and_l1_is_scored(tmp_path, parent7b, monkeypatch):
    man7, plans = parent7b
    tree3 = build_dev_tree(tmp_path / "t3", "external3b", n_req=40, s0_req=40)
    _drop_load(monkeypatch, "external3b", 0.20)  # OPEN-DEV-3B TRAIN at 0.40-0.85, not the signed (0.20, 0.85)
    fit3 = _with_mu(pv4.fit_3b_v4(tree3.campaign, tree3.assets, tree3.config, parent=man7))
    assert fit3.selection_report is None and fit3.s0_identity is None
    refit = fit3.mean_preservation["refit_3b"]
    assert refit["family"] == man7.winning_family and refit["loads"] == [0.4, 0.75, 0.85]
    assert "gamma_rho_identified" in refit  # A6 flag kept
    runs = _fixture_runs(plans, "external3b", ("E5",))
    bundles = [_final_bundle(rid, plans[rid], fit3.deadlines_s) for rid in runs]
    q1 = dict(man7.freeze_context.evaluation_policy["queue_policy"]["q1_state_contract"])
    man3 = pv4.freeze_3b_v4(fit3, parent=man7, q1_state_contract=q1,
                            final_schedule_hashes=_final_hashes(plans, "external3b", bundles), final_plans=plans)
    assert man3.service_model is None and man3.selection_report is None
    b3 = pv4.v4_block(man3)
    assert b3["m3_status"]["status"] == pv4.M3_3B_RHO_NOM_RANGE
    assert "(0.4, 0.85)" in b3["m3_status"]["reason"] and "Q31" in b3["m3_status"]["reason"]
    assert b3["wp5_status"]["status"] == "UNSUPPORTED" and b3["refit_3b"] == refit
    pv4.verify_carried_manifest(man3, parent=man7)
    info = pv4.write_v4_freeze_bundle(man3, tmp_path / "m3", sealed_final_inventory_sha256="ab" * 32,
                                      g5_diagnostic=pv4.g5_not_evaluated_status(pv4.G5_NOT_EVALUATED_3B),
                                      parent_manifest_sha256=man7.manifest_sha256)
    loaded, _sha = sm.load_frozen_model_bundle(info["manifest_path"], info["receipt_path"],
                                               expected_receipt_sha256=info["receipt_sha256"])
    assert loaded == man3
    out = pv4.evaluate_e5_v4(man7, man3, bundles, expected_sha256_7b=man7.manifest_sha256,
                             expected_sha256_3b=man3.manifest_sha256)
    cal = out["transfer_modes"]["CALIBRATED"]
    for cell in cal["cells"].values():
        for met in ("mean", "p95", "p99", "deadline"):
            assert cell["L1"]["metrics"][met]["verdict"] in {"PASS", "FAIL", "INCONCLUSIVE"}
        assert cell["M3-online"]["status"] == pv4.M3_3B_RHO_NOM_RANGE and cell["M3-online"]["metrics"] is None
    # ZERO_SHOT still uses the 7B models
    zs = out["transfer_modes"]["ZERO_SHOT"]
    assert zs["manifest_sha256"] == man7.manifest_sha256
    assert "mean_total_s" in zs["per_run"][bundles[0]["run_id"]]["M3-online"]
