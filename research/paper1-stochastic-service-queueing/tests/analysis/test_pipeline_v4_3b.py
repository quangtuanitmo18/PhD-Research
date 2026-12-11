"""DR-2 R4.6 3B kernel refit with the 7B family (Plan D Task 6 additions A3, A5, A6 of reviewer ruling
2026-12-07 C.2; record 1 of 2026-12-07 §1, §5: OPEN-DEV-3B TRAIN at 0.20, 0.40, 0.75, 0.85; index
ruling 2026-12-05 §4.2 D: the Duan factor is re-estimated on 3B TRAIN when the 7B winner was smeared).

``pipeline_v4.refit_3b_kernel`` is the refit step of ``fit_3b_v4``. Plan D Task 6 (reviewer ruling
2026-12-08 Q7/Q26 (second ruling Q27); index ruling 2026-12-05: 3B manifest CARRIED_FROM_7B):
``fit_3b_v4`` / ``freeze_3b_v4`` on the v4 DEV-3B fixture, the carried 7B selection report bound by
digest, the 3B receipt. Synthetic data and fixture digests only; no FINAL or sealed-final data.
"""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.adapter import model_rows as mr
from analysis.adapter.common import plan_field, run_plans
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import wp5_contract, wp5_gates
from tests.analysis.test_pipeline_v4_freeze import _contract, _hashes
from tests.analysis.v4_dev_tree_fixture import GAMMA_RHO, build_dev_tree


@pytest.fixture(scope="module")
def tree3b(tmp_path_factory):
    return build_dev_tree(tmp_path_factory.mktemp("dev3b"), "external3b", n_req=40, s0_req=40)


@pytest.fixture(scope="module")
def dev3b(tree3b):
    rows, _ = mr.model_rows_v4(tree3b.campaign, tree3b.assets, splits=["TRAIN"], plans=run_plans(tree3b.config))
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


# ------------------------------------------------------------------ Plan D Task 6: fit_3b_v4 / freeze_3b_v4

FINAL_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "nvidia-campaign-v4-final.toml"
SEALED = "ab" * 32  # fixture digest, not a sealed-final inventory
CARRIED_FIELDS = ("winning_family", "mean_crps_by_family", "per_run_crps_by_family", "candidate_order",
                  "candidate_failures", "numerical_diagnostics_by_family", "crps_policy")


@pytest.fixture(scope="module")
def world7b(tmp_path_factory):
    tree = build_dev_tree(tmp_path_factory.mktemp("dev7b"))
    fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    rows, _ = mr.model_rows_v4(tree.campaign, tree.assets, splits=["TRAIN", "SELECTION"], plans=run_plans(tree.config))
    dev = pv4.dev_row_sets(rows, model_id="main7b", require_selection=True)
    final_plans = run_plans(FINAL_CONFIG)
    man = pv4.freeze_v4(fit, q1_state_contract=_contract(fit), final_schedule_hashes=_hashes(final_plans),
                        final_plans=final_plans, h1b=None, train_rho_rows=list(dev.train_rho))
    return man, final_plans


@pytest.fixture(scope="module")
def man7b(world7b):
    return world7b[0]


@pytest.fixture(scope="module")
def fit3b(tree3b, man7b):
    return pv4.fit_3b_v4(tree3b.campaign, tree3b.assets, tree3b.config, parent=man7b)


def _q1_of(manifest):
    return dict(manifest.freeze_context.evaluation_policy["queue_policy"]["q1_state_contract"])


def _freeze3b(fit3b, man7b, final_plans, dev3b, **over):
    kw = {"parent": man7b, "q1_state_contract": _q1_of(man7b),
          "final_schedule_hashes": _hashes(final_plans, "external3b"), "final_plans": final_plans,
          "train_rho_rows": list(dev3b.train_rho)}
    kw.update(over)
    return pv4.freeze_3b_v4(kw.pop("fit", fit3b), **kw)


def test_fit_3b_v4_on_v4_dev3b_fixture(fit3b, man7b, dev3b, tree3b):
    """A3: fit_3b_v4 on the v4 DEV-3B tree (CL-MIX1-3B, OPEN-DEV-3B, external3b): the 7B family and its
    carried report, theta / B0 / hazard / mu-hat / deadline grid on 3B TRAIN."""
    from analysis.adapter.common import frozen_deadlines_s, load_scenario_freeze

    rep, parent = fit3b.selection_report, man7b.selection_report
    assert fit3b.model_id == "external3b" and rep.scoring_mode == sm.CARRIED_SCORING_MODE == "CARRIED_FROM_7B"
    for name in CARRIED_FIELDS:
        assert getattr(rep, name) == getattr(parent, name), name
    assert rep.winning_model != parent.winning_model and rep.winning_model.family == parent.winning_family
    assert rep.winning_model.rho_nom_clamp == sm.RHO_NOM_CLAMP_BY_MODEL["external3b"]
    prov = fit3b.provenance
    assert prov["evidence_kind"] == sm.CARRIED_EVIDENCE_KIND == "CARRIED_FROM_7B_SELECTION"
    assert prov["train_split_sha256"] == mr.split_sha256(dev3b.train_kernel)
    assert prov["train_rho_split_sha256"] == mr.split_sha256(dev3b.train_rho)
    psp = man7b.freeze_context.selection_provenance
    assert prov["selection_split_sha256"] == psp["selection_split_sha256"]
    assert prov["selection_run_ids"] == psp["selection_run_ids"]
    assert prov["parent_manifest_sha256"] == man7b.manifest_sha256
    assert prov["parent_selection_report_sha256"] == sm.carried_selection_report_sha256(parent)
    assert set(prov["train_run_ids"]) == {r["run_id"] for r in dev3b.train_kernel}
    assert fit3b.deadlines_s == tuple(frozen_deadlines_s(load_scenario_freeze(tree3b.campaign), "external3b"))
    assert fit3b.baseline.family == "token_linear" and fit3b.baseline != man7b.baseline_service_model
    assert list(fit3b.length_model.weights) != list(man7b.length_model.weights)
    assert fit3b.s0_identity is not None and fit3b.lambda_cap_rps is not None
    assert fit3b.h3["status"] == "NOT_EVALUATED" and fit3b.q_adm_residual["status"] == "NOT_EVALUATED"
    assert fit3b.hazard_side_check["status"] == "NOT_EVALUATED" and fit3b.b4_fallback_rows_by_family == {}
    refit = fit3b.mean_preservation["refit_3b"]
    assert refit["fit_rows"] == "OPEN-DEV-3B TRAIN" and refit["n_rows"] == len(dev3b.train_rho)
    assert refit["gamma_rho_identified"] is True and refit["loads"] == [0.2, 0.4, 0.75, 0.85]
    # the DEV fit file round-trips with the carried report
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        info = pv4.write_dev_fit(fit3b, Path(d) / "f")
        assert pv4.load_dev_fit(Path(info["path"]), expected_sha256=info["sha256"]) == fit3b


def test_carried_report_verifies_and_binds_parent(fit3b, man7b, world7b, dev3b):
    final_plans = world7b[1]
    m3 = _freeze3b(fit3b, man7b, final_plans, dev3b)
    sm.verify_model_manifest(m3, m3.manifest_sha256)
    sp = m3.freeze_context.selection_provenance
    assert sp["parent_manifest_sha256"] == man7b.manifest_sha256
    assert m3.winning_family == man7b.winning_family and m3.service_model != man7b.service_model
    assert m3.selection_report.mean_crps_by_family == man7b.selection_report.mean_crps_by_family
    assert m3.service_model.rho_nom_clamp == (0.20, 0.85)
    pv4.verify_carried_manifest(m3, parent=man7b)
    b = pv4.v4_block(m3)
    assert b["rho_fit_rows"] == "OPEN-DEV-3B TRAIN"
    assert b["refit_3b"]["run_ids"] == sorted({r["run_id"] for r in dev3b.train_rho})
    assert b["refit_3b"]["gamma_rho_identified"] is True
    # reviewer ruling 2026-12-08 Q31 (a): the 3B contract keeps 7B's K rule and state_subset, but its
    # max_supported_c_adm is WP5 F3 support on 3B's own fit rows (here 1), not 7B's; sha recomputed
    q3, q7 = _q1_of(m3), _q1_of(man7b)
    own = fit3b.mean_preservation["g3_support_3b"]["max_supported_c_adm"]
    assert own == 1 and q3["max_supported_c_adm"] == own != q7["max_supported_c_adm"]
    drop = ("max_supported_c_adm", "contract_sha256")
    assert {k: v for k, v in q3.items() if k not in drop} == {k: v for k, v in q7.items() if k not in drop}
    assert q3["contract_sha256"] == wp5_contract.compute_contract_sha256(q3) != q7["contract_sha256"]
    assert b["wp5_status"] == {"status": "FROZEN_WP5", "contract_sha256": q3["contract_sha256"]}
    assert b["g3_support_3b"] == fit3b.mean_preservation["g3_support_3b"]
    assert b["b4_fallback_rows_by_family"] == {}
    qp = m3.freeze_context.evaluation_policy["queue_policy"]
    e5 = {rid for rid, p in final_plans.items() if plan_field(p, "model_id") == "external3b"}
    assert set(qp["final_schedule_sha256_by_run"]) == e5
    assert {plan_field(final_plans[r], "stage") for r in e5} == {"E5"}
    assert m3.freeze_context.evaluation_policy["deadlines_s"] == list(fit3b.deadlines_s)


def test_carried_report_tampered_parent_digest_refused(fit3b, man7b, world7b, dev3b, tmp_path):
    final_plans = world7b[1]
    # a fit whose recorded parent digest is not the manifest given
    bad_prov = {**fit3b.provenance, "parent_selection_report_sha256": "f" * 64}
    with pytest.raises(sm.ManifestIntegrityError, match="parent_selection_report_sha256"):
        _freeze3b(dataclasses.replace(fit3b, provenance=bad_prov), man7b, final_plans, dev3b)
    m3 = _freeze3b(fit3b, man7b, final_plans, dev3b)
    # a carried report whose CRPS values differ from the parent digest is refused (verify and load)
    rep = m3.selection_report
    fam = rep.winning_family
    runs = dict(rep.per_run_crps_by_family[fam])
    first = min(runs)
    runs[first] *= 0.5
    per_run = {**rep.per_run_crps_by_family, fam: runs}
    mean = {**rep.mean_crps_by_family, fam: math.fsum(runs.values()) / len(runs)}
    tampered = dataclasses.replace(rep, per_run_crps_by_family=per_run, mean_crps_by_family=mean)
    bad = dataclasses.replace(m3, selection_report=tampered, mean_crps_by_family=mean)  # winner stays (lower)
    with pytest.raises(sm.ManifestIntegrityError, match="parent_selection_report_sha256"):
        sm.model_manifest_payload(bad)
    with pytest.raises(sm.ManifestIntegrityError, match="parent_selection_report_sha256"):
        sm.model_manifest_payload(dataclasses.replace(
            m3, selection_report=dataclasses.replace(rep, candidate_failures={**rep.candidate_failures,
                                                                              "lognormal_q": "x"},
                                                     candidate_order=(*rep.candidate_order, "lognormal_q"))))
    out = sm.write_frozen_model_bundle(m3, tmp_path / "m3", sealed_final_inventory_sha256=SEALED)
    body = json.loads(Path(out["manifest_path"]).read_text())
    body["freeze_context"]["selection_provenance"]["parent_selection_report_sha256"] = "e" * 64
    with pytest.raises(sm.ManifestIntegrityError, match="parent_selection_report_sha256"):
        sm._validate_freeze_context(sm._freeze_context_from_payload(body["freeze_context"]),
                                    service_model=m3.service_model, length_model=m3.length_model,
                                    selection_report=m3.selection_report)
    # a carried report without its parent keys, or a non-carried report with them, is refused
    sp = dict(m3.freeze_context.selection_provenance)
    for key in ("parent_manifest_sha256", "parent_selection_report_sha256"):
        ctx = dataclasses.replace(m3.freeze_context, selection_provenance={k: v for k, v in sp.items() if k != key})
        with pytest.raises(sm.ManifestIntegrityError, match=key):
            sm.verify_model_manifest(dataclasses.replace(m3, freeze_context=ctx), m3.manifest_sha256)
    ctx7 = dataclasses.replace(man7b.freeze_context, selection_provenance={
        **man7b.freeze_context.selection_provenance, "parent_manifest_sha256": "c" * 64})
    with pytest.raises(sm.ManifestIntegrityError, match="parent"):
        sm.verify_model_manifest(dataclasses.replace(man7b, freeze_context=ctx7), man7b.manifest_sha256)
    # the parent check refuses another parent
    with pytest.raises(ValueError, match="parent"):
        pv4.verify_carried_manifest(m3, parent=m3)


def test_7b_manifest_bytes_unchanged_by_carried_branch(fit3b, man7b, world7b, dev3b, tmp_path):
    before = sm._canonical_json_bytes(sm.model_manifest_payload(man7b))
    sm.verify_model_manifest(man7b, man7b.manifest_sha256)
    _freeze3b(fit3b, man7b, world7b[1], dev3b)
    assert sm._canonical_json_bytes(sm.model_manifest_payload(man7b)) == before
    assert man7b.selection_report.scoring_mode == "ONLINE"
    sp7 = man7b.freeze_context.selection_provenance
    assert "parent_manifest_sha256" not in sp7 and sp7["evidence_kind"] == pv4.DEV_FIT_EVIDENCE_KIND
    assert pv4.v4_block(man7b)["rho_fit_rows"] == "OPEN-DEV TRAIN" and "refit_3b" not in pv4.v4_block(man7b)


def test_3b_never_scores_selection(tree3b, man7b, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("3B has no SELECTION (DR-4): nothing is scored")

    for name in ("_score_fitted_family_on_selection", "select_service_family", "select_service_family_v4",
                 "mean_preservation_check"):
        monkeypatch.setattr(sm, name, boom)
    fit = pv4.fit_3b_v4(tree3b.campaign, tree3b.assets, tree3b.config, parent=man7b)
    assert fit.selection_report.scoring_mode == "CARRIED_FROM_7B"


def test_fit_3b_v4_refusals(tree3b, man7b, fit3b):
    with pytest.raises(TypeError, match="7B"):
        pv4.fit_3b_v4(tree3b.campaign, tree3b.assets, tree3b.config, parent=None)
    m_bad = dataclasses.replace(man7b, manifest_sha256="0" * 64)
    with pytest.raises(sm.ManifestIntegrityError):
        pv4.fit_3b_v4(tree3b.campaign, tree3b.assets, tree3b.config, parent=m_bad)


def test_freeze_3b_v4_refusals(fit3b, man7b, world7b, dev3b):
    final_plans = world7b[1]
    m3 = _freeze3b(fit3b, man7b, final_plans, dev3b)
    # the parent must be the 7B v4 freeze the fit was made from
    with pytest.raises(ValueError, match="parent"):
        _freeze3b(fit3b, m3, final_plans, dev3b)
    # E5 schedule hashes only
    with pytest.raises(ValueError, match="final_schedule_hashes"):
        _freeze3b(fit3b, man7b, final_plans, dev3b, final_schedule_hashes=_hashes(final_plans))
    # the queue contract is the parent's frozen one (K rule kept, DR-2 R4.6) or UNSUPPORTED with a reason
    other = {**_q1_of(man7b), "K": 12}
    with pytest.raises(ValueError, match="q1_state_contract"):
        _freeze3b(fit3b, man7b, final_plans, dev3b, q1_state_contract=other)
    un = _freeze3b(fit3b, man7b, final_plans, dev3b,
                   q1_state_contract={"status": "UNSUPPORTED", "reason": "3B outside WP5 support"})
    assert pv4.v4_block(un)["wp5_status"] == {"status": "UNSUPPORTED", "reason": "3B outside WP5 support"}
    # the *_rho refit is frozen with its OPEN-DEV-3B TRAIN rows (clamp (0.20, 0.85) checked)
    with pytest.raises(ValueError, match="train_rho"):
        _freeze3b(fit3b, man7b, final_plans, dev3b, train_rho_rows=None)
    with pytest.raises(ValueError, match="train_rho"):
        _freeze3b(fit3b, man7b, final_plans, dev3b, train_rho_rows=list(dev3b.train_rho)[1:])
    # a 7B fit is frozen by freeze_v4
    with pytest.raises(ValueError, match="external3b"):
        _freeze3b(dataclasses.replace(fit3b, model_id="main7b"), man7b, final_plans, dev3b)
    # freeze_v4 refuses a 3B fit
    with pytest.raises(ValueError, match="freeze_3b_v4"):
        pv4.freeze_v4(fit3b, q1_state_contract=_q1_of(man7b), final_schedule_hashes=_hashes(final_plans, "external3b"),
                      final_plans=final_plans, h1b=None, train_rho_rows=list(dev3b.train_rho))


def test_3b_freeze_bundle_receipt(fit3b, man7b, world7b, dev3b, tmp_path):
    m3 = _freeze3b(fit3b, man7b, world7b[1], dev3b)
    g5 = pv4.g5_not_evaluated_status(pv4.G5_NOT_EVALUATED_3B)
    info = pv4.write_v4_freeze_bundle(m3, tmp_path / "m3", sealed_final_inventory_sha256=SEALED, g5_diagnostic=g5,
                                      parent_manifest_sha256=man7b.manifest_sha256)
    r = sm.read_verified_freeze_receipt(info["receipt_path"], expected_receipt_sha256=info["receipt_sha256"])
    assert r["parent_manifest_sha256"] == man7b.manifest_sha256 and r["g5_diagnostic"] == g5
    assert r["refit_3b"] == pv4.v4_block(m3)["refit_3b"]
    assert r["refit_3b"]["fit_rows"] == "OPEN-DEV-3B TRAIN" and r["refit_3b"]["gamma_rho_identified"] is True
    assert r["refit_3b"]["run_ids"] == sorted({x["run_id"] for x in dev3b.train_rho})
    loaded, sha = sm.load_frozen_model_bundle(info["manifest_path"], info["receipt_path"],
                                              expected_receipt_sha256=info["receipt_sha256"])
    assert sha == m3.manifest_sha256 and loaded.selection_report.scoring_mode == "CARRIED_FROM_7B"
    # the refit block is covered by receipt_sha256
    body = json.loads(Path(info["receipt_path"]).read_text())
    body["refit_3b"]["gamma_rho_identified"] = False
    Path(info["receipt_path"]).write_text(json.dumps(body))
    with pytest.raises(sm.ManifestIntegrityError, match="receipt_sha256"):
        sm.read_verified_freeze_receipt(info["receipt_path"], expected_receipt_sha256=info["receipt_sha256"])
    # refusals: parent missing or not the manifest's parent; an evaluated G5 status (3B has no SELECTION)
    for bad in (None, "cd" * 32):
        with pytest.raises(ValueError, match="parent_manifest_sha256"):
            pv4.write_v4_freeze_bundle(m3, tmp_path / "x", sealed_final_inventory_sha256=SEALED, g5_diagnostic=g5,
                                       parent_manifest_sha256=bad)
    ev = {**g5, "outcome": "PASS", "adequacy_decision": "ADEQUATE_IN_DECLARED_REGION", "report_sha256": "a" * 64}
    with pytest.raises(ValueError, match="G5"):
        pv4.write_v4_freeze_bundle(m3, tmp_path / "x", sealed_final_inventory_sha256=SEALED, g5_diagnostic=ev,
                                   parent_manifest_sha256=man7b.manifest_sha256)
    # a 7B freeze takes no parent
    with pytest.raises(ValueError, match="parent_manifest_sha256"):
        pv4.write_v4_freeze_bundle(man7b, tmp_path / "x", sealed_final_inventory_sha256=SEALED,
                                   g5_diagnostic=g5, parent_manifest_sha256=man7b.manifest_sha256)
    # refit_3b is written only with a parent (v2 receipt)
    with pytest.raises(sm.ManifestIntegrityError, match="refit_3b"):
        sm.write_frozen_model_bundle(m3, tmp_path / "y", sealed_final_inventory_sha256=SEALED,
                                     refit_3b=r["refit_3b"])
    assert not (tmp_path / "x").exists() and not (tmp_path / "y").exists()


# ------------------------------------------------------------------ reviewer ruling 2026-12-08 Q31 (a)


def test_3b_support_is_the_gates_g3_support_on_3b_rows(fit3b, man7b, tree3b):
    """Q31 (a): 3B's max_supported_c_adm is computed on 3B's own fit rows exactly as the gate computes
    g3_support for external3b (coverage_rows with the MIX1 L-bin filter, the winning family's stages)."""
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.coverage_gates_v4 import coverage_rows

    loaded = load_rows(tree3b.campaign, tree3b.assets, splits=["TRAIN"])
    gate = wp5_gates.g3_support(coverage_rows(loaded, model_id="external3b", with_stage=True), k=wp5_gates.K_CONFIGURED,
                                winning_family=man7b.winning_family, model_id="external3b")
    assert fit3b.mean_preservation["g3_support_3b"] == json.loads(json.dumps(gate))  # JSON form: str keys


def test_3b_without_support_is_unsupported_with_a_reason(tree3b, man7b, world7b, dev3b, monkeypatch):
    """Q31 (a): support below 1 on 3B's rows -> 3B M3 UNSUPPORTED with a reason (the kernel is frozen,
    L1 / L1-const inputs too)."""
    monkeypatch.setattr(wp5_gates, "N_MIN", 10**9)
    fit = pv4.fit_3b_v4(tree3b.campaign, tree3b.assets, tree3b.config, parent=man7b)
    assert fit.mean_preservation["g3_support_3b"]["max_supported_c_adm"] == 0
    m3 = _freeze3b(fit, man7b, world7b[1], dev3b)
    b = pv4.v4_block(m3)
    assert b["wp5_status"]["status"] == "UNSUPPORTED" and "Q31 (a)" in b["wp5_status"]["reason"]
    assert _q1_of(m3) == b["wp5_status"] and m3.service_model is not None


def test_3b_with_full_support_keeps_the_parents_contract(tmp_path, man7b, world7b):
    """Q31 (a): with WP5 F3 support up to K on 3B's own rows, the 3B contract equals the parent's
    (DR-2 R4.6), so CALIBRATED M3-online is scored for E5 (test_pipeline_v4_evaluate e5_world)."""
    tree = build_dev_tree(tmp_path / "t3", "external3b", n_req=208, s0_req=40, burst_open_dev=True)
    rows, _ = mr.model_rows_v4(tree.campaign, tree.assets, splits=["TRAIN"], plans=run_plans(tree.config))
    dev = pv4.dev_row_sets(rows, model_id="external3b", require_selection=False)
    fit = pv4.fit_3b_v4(tree.campaign, tree.assets, tree.config, parent=man7b)
    assert fit.mean_preservation["g3_support_3b"]["max_supported_c_adm"] == 16
    m3 = _freeze3b(fit, man7b, world7b[1], dev)
    assert _q1_of(m3) == _q1_of(man7b)


def test_g1_3b_not_passed_makes_the_3b_m3_unsupported(tree3b, man7b, world7b, dev3b, monkeypatch):
    """Gate readings note 2026-12-11 §1 point 2: a G1-3B file (wp5_attest) whose outcome is not PASS makes the 3B M3
    UNSUPPORTED with the reason (Q31 (a) principle); PASS and no file leave the 3B contract as before."""
    monkeypatch.setattr(wp5_gates, "N_MIN", 1)
    fit = pv4.fit_3b_v4(tree3b.campaign, tree3b.assets, tree3b.config, parent=man7b)
    assert fit.mean_preservation["g3_support_3b"]["max_supported_c_adm"] >= 1
    plain = pv4.v4_block(_freeze3b(fit, man7b, world7b[1], dev3b))
    assert plain["wp5_status"]["status"] == "FROZEN_WP5"
    passed = pv4.v4_block(_freeze3b(fit, man7b, world7b[1], dev3b, g1_3b={"outcome": "PASS", "sha256": "a" * 64}))
    assert passed["wp5_status"] == plain["wp5_status"]
    for outcome in ("FAIL", "INCONCLUSIVE"):
        m3 = _freeze3b(fit, man7b, world7b[1], dev3b, g1_3b={"outcome": outcome, "sha256": "b" * 64})
        b = pv4.v4_block(m3)
        assert b["wp5_status"]["status"] == "UNSUPPORTED"
        assert b["wp5_status"]["reason"].startswith(pv4.G1_3B_NOT_PASSED) and "b" * 64 in b["wp5_status"]["reason"]
        assert _q1_of(m3) == b["wp5_status"] and m3.service_model is not None
    assert _q1_of(man7b)["status"] == "FROZEN_WP5"  # the 7B gate is not affected


def test_read_g1_3b_binds_the_file_by_its_sha256(tmp_path):
    import hashlib

    path = tmp_path / "g1-3b.json"
    path.write_text(json.dumps({"gate": "G1-3B", "outcome": "FAIL", "evidence": ["x"], "note": "n"}))
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert pv4.read_g1_3b(path, sha)["outcome"] == "FAIL"
    with pytest.raises(ValueError, match="G1_3B_NOT_PASSED"):
        pv4.read_g1_3b(path, "0" * 64)
    other = tmp_path / "g1.json"
    other.write_text(json.dumps({"gate": "G1", "outcome": "PASS", "evidence": [], "note": None}))
    with pytest.raises(ValueError, match="expected 'G1-3B'"):
        pv4.read_g1_3b(other, hashlib.sha256(other.read_bytes()).hexdigest())
    args = pv4._parser().parse_args(["freeze-3b", "--out", "o", "--campaign-dir", "c", "--asset-root", "a",
                                     "--config", "k", "--dev-fit", "f", "--dev-fit-sha256", "s", "--wp5-contract",
                                     "w", "--final-config", "fc", "--final-schedule-hashes", "h",
                                     "--sealed-final-inventory-sha256", "x", "--g1-3b", str(path),
                                     "--g1-3b-sha256", sha])
    assert args.g1_3b == path and args.g1_3b_sha256 == sha
