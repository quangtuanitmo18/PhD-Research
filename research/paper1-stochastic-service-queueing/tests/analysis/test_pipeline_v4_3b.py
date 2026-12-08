"""DR-2 R4.6 3B kernel refit with the 7B family (Plan D Task 6 additions A3, A5, A6 of reviewer ruling
2026-12-07 C.2; record 1 of 2026-12-07 §1, §5: OPEN-DEV-3B TRAIN at 0.20, 0.40, 0.75, 0.85; index
ruling 2026-12-05 §4.2 D: the Duan factor is re-estimated on 3B TRAIN when the 7B winner was smeared).

``pipeline_v4.refit_3b_kernel`` is the refit step of ``fit_3b_v4`` (Plan D Task 6, not built here: it
needs the carried 7B selection report and the parent manifest of Tasks 5-6). Synthetic data only.
"""

from __future__ import annotations

import math

import pytest

import analysis.main.service_model as sm
from analysis.adapter import model_rows as mr
from analysis.adapter.common import run_plans
from analysis.main import pipeline_v4 as pv4
from tests.analysis.v4_dev_tree_fixture import GAMMA_RHO, build_dev_tree


@pytest.fixture(scope="module")
def dev3b(tmp_path_factory):
    tree = build_dev_tree(tmp_path_factory.mktemp("dev3b"), "external3b", n_req=40, s0_req=40)
    rows, _ = mr.model_rows_v4(tree.campaign, tree.assets, splits=["TRAIN"], plans=run_plans(tree.config))
    return pv4.dev_row_sets(rows, model_id="external3b", require_selection=False)


def test_3b_refit_on_v4_dev3b_tree(dev3b):
    """A3: the v4 DEV-3B stage names (CL-MIX1-3B, OPEN-DEV-3B) and model_id external3b, read from a
    campaign tree through model_rows_v4, not 7B-shaped rows."""
    assert {r["stage"] for r in dev3b.train_kernel} == {"CL-MIX1-3B", "OPEN-DEV-3B"}
    model, rec = pv4.refit_3b_kernel(dev3b, family="lognormal_rho", smeared=False)
    assert model.rho_nom_clamp == sm.RHO_NOM_CLAMP_BY_MODEL["external3b"] == (0.20, 0.85)
    assert rec["fit_rows"] == "OPEN-DEV-3B TRAIN" and rec["n_rows"] == len(dev3b.train_rho)
    assert rec["loads"] == [0.2, 0.4, 0.75, 0.85] and rec["gamma_rho_identified"] is True
    assert rec["gamma_rho"] == pytest.approx(GAMMA_RHO, abs=0.1)
    base, base_rec = pv4.refit_3b_kernel(dev3b, family="gamma", smeared=False)
    assert base_rec["fit_rows"] == "CL-MIX1-3B + OPEN-DEV-3B NATURAL_EOS TRAIN"
    assert base_rec["n_rows"] == len(dev3b.train_kernel) and "gamma_rho_identified" not in base_rec
    assert base.rho_nom_clamp is None


def test_3b_rho_winner_refit_uses_open_dev_3b_only(dev3b, monkeypatch):
    seen = []
    real = sm.fit_service
    monkeypatch.setattr(sm, "fit_service", lambda rows, fam, *a, **k: (seen.append(rows), real(rows, fam, *a, **k))[1])
    duan_rows = []
    real_duan = sm.duan_mean_scale
    monkeypatch.setattr(sm, "duan_mean_scale", lambda m, rows: (duan_rows.append(rows), real_duan(m, rows))[1])
    model, rec = pv4.refit_3b_kernel(dev3b, family="weibull_rho", smeared=True)
    assert len(seen) == 1 and {r["stage"] for r in seen[0]} == {"OPEN-DEV-3B"}
    assert {r["request_id"] for r in seen[0]} == {r["request_id"] for r in dev3b.train_rho}
    assert duan_rows == seen  # the Duan factor on the same 3B rows (index ruling §4.2 D)
    assert rec["mean_scale"] is not None and rec["run_ids"] == sorted({r["run_id"] for r in dev3b.train_rho})
    assert rec["mean_preservation"].startswith("NOT_CHECKED")
    unscaled = real(list(dev3b.train_rho), "weibull_rho", model.contract)
    assert model.weights_natural[0] == pytest.approx(unscaled.weights_natural[0] + math.log(rec["mean_scale"]))


def test_3b_rho_refit_rejects_missing_rho_target(dev3b):
    broken = pv4.DevRows(**{**dev3b.__dict__, "train_rho": (
        {**dev3b.train_rho[0], "rho_target": None}, *dev3b.train_rho[1:])})
    with pytest.raises(ValueError, match="rho_target"):
        pv4.refit_3b_kernel(broken, family="lognormal_rho", smeared=False)
    seven = pv4.DevRows(**{**dev3b.__dict__, "model_id": "main7b"})
    with pytest.raises(ValueError, match="external3b"):
        pv4.refit_3b_kernel(seven, family="lognormal_rho", smeared=False)
    with pytest.raises(ValueError, match="FAMILIES_V4"):
        pv4.refit_3b_kernel(dev3b, family="lognormal_rho_q", smeared=False)


def test_3b_rho_single_load_flagged(dev3b):
    """A6: fewer than 2 distinct loads -> gamma_rho_identified false, with the fitted gamma and the
    loads. Record 1 §1/§5 gives OPEN-DEV-3B four TRAIN loads, so the flag is false on the signed
    design (test above); it fires only if the refit rows hold one load."""
    one = tuple(r for r in dev3b.train_rho if r["rho_target"] == 0.75)
    single = pv4.DevRows(**{**dev3b.__dict__, "train_rho": one})
    model, rec = pv4.refit_3b_kernel(single, family="lognormal_rho", smeared=False)
    assert rec["loads"] == [0.75] and rec["gamma_rho_identified"] is False
    assert rec["gamma_rho"] == model.weights_natural[4]
