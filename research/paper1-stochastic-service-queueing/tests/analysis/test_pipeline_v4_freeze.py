"""Plan D Task 5: model-freeze receipt v2 (sealed-final digest, parent manifest, G5 status) and the
7B v4 freeze (``freeze_v4``, ``v4_block``, ``write_v4_freeze_bundle``).

Sample-size record 2026-12-04 §6D.2 a (every MF receipt carries ``sealed_final_inventory_sha256``);
record 2 of 2026-12-07 §1.2 and reviewer ruling 2026-12-08 Q7 / Q26 (a) (second ruling Q27): order =
technical gates -> freeze FROZEN_WP5 -> G5 on the frozen contract -> G5 status in the v2 receipt;
record 1 of 2026-12-07 §5b and reviewer ruling 2026-12-08 Q13 (per-model rho_nom clamp, stored and
checked at freeze). Synthetic DEV tree and fixture digests only; no FINAL or sealed-final data.
"""

from __future__ import annotations

import dataclasses
import hashlib
import inspect
import json
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.adapter.common import plan_field, run_plans
from analysis.adapter.model_rows import model_rows_v4
from analysis.main import pipeline_v4 as pv4
from analysis.main.evaluate import compute_fitted_model_sha256
from analysis.preregistered import wp5_contract
from tests.analysis.t8_fixtures import make_t8_freeze_fixture
from tests.analysis.v4_dev_tree_fixture import build_dev_tree

REPO = Path(__file__).resolve().parents[2]
FINAL_CONFIG = REPO / "configs" / "nvidia-campaign-v4-final.toml"
V1_KEYS = {
    "schema_version", "manifest_schema_version", "manifest_payload_sha256", "manifest_file_sha256",
    "selection_provenance_sha256", "source_inventory_sha256", "crps_policy_schema_version",
    "crps_implementation_version", "units", "winning_family", "receipt_sha256",
}
SEALED = "ab" * 32  # fixture digest, not a sealed-final inventory


# ------------------------------------------------------------------ receipt v2 (service_model)


def test_v1_receipt_key_set_unchanged(tmp_path):
    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    out = sm.write_frozen_model_bundle(manifest, tmp_path / "v1")
    assert set(out["receipt"]) == V1_KEYS
    assert out["receipt"]["schema_version"] == sm.MODEL_FREEZE_RECEIPT_SCHEMA_V1
    v2 = sm.write_frozen_model_bundle(manifest, tmp_path / "v2", sealed_final_inventory_sha256=SEALED)
    assert set(v2["receipt"]) == V1_KEYS | {"sealed_final_inventory_sha256"}  # no parent key unless asked


def test_receipt_v2_parent_manifest_and_read_verified(tmp_path):
    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    out = sm.write_frozen_model_bundle(manifest, tmp_path / "p", sealed_final_inventory_sha256=SEALED,
                                       parent_manifest_sha256="cd" * 32)
    r = sm.read_verified_freeze_receipt(out["receipt_path"], expected_receipt_sha256=out["receipt_sha256"])
    assert r["schema_version"] == sm.MODEL_FREEZE_RECEIPT_SCHEMA_V2
    assert r["sealed_final_inventory_sha256"] == SEALED and r["parent_manifest_sha256"] == "cd" * 32
    sm.load_frozen_model_bundle(out["manifest_path"], out["receipt_path"], expected_receipt_sha256=out["receipt_sha256"])
    nul = sm.write_frozen_model_bundle(manifest, tmp_path / "n", sealed_final_inventory_sha256=SEALED,
                                       parent_manifest_sha256=None)
    assert nul["receipt"]["parent_manifest_sha256"] is None
    v1 = sm.write_frozen_model_bundle(manifest, tmp_path / "v1")
    assert sm.read_verified_freeze_receipt(v1["receipt_path"], expected_receipt_sha256=v1["receipt_sha256"]) == v1["receipt"]
    with pytest.raises(sm.ManifestIntegrityError, match="expected_receipt_sha256"):
        sm.read_verified_freeze_receipt(out["receipt_path"], expected_receipt_sha256=nul["receipt_sha256"])
    # the parent digest is covered by receipt_sha256
    body = json.loads(Path(out["receipt_path"]).read_text())
    body["parent_manifest_sha256"] = "ef" * 32
    Path(out["receipt_path"]).write_text(json.dumps(body))
    with pytest.raises(sm.ManifestIntegrityError, match="receipt_sha256"):
        sm.read_verified_freeze_receipt(out["receipt_path"], expected_receipt_sha256=out["receipt_sha256"])
    # a parent needs the v2 receipt, and a hex64 digest
    with pytest.raises(sm.ManifestIntegrityError, match="parent_manifest_sha256"):
        sm.write_frozen_model_bundle(manifest, tmp_path / "x1", parent_manifest_sha256="cd" * 32)
    with pytest.raises(sm.ManifestIntegrityError, match="parent_manifest_sha256"):
        sm.write_frozen_model_bundle(manifest, tmp_path / "x2", sealed_final_inventory_sha256=SEALED,
                                     parent_manifest_sha256="xyz")


# ------------------------------------------------------------------ fitted-model identity (clamp)


def test_fitted_model_identity_binds_the_rho_clamp_of_rho_models_only(monkeypatch):
    import analysis.main.evaluate as ev

    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    rep, lm = manifest.selection_report, manifest.length_model
    win = rep.winning_model
    assert win.rho_nom_clamp is None
    s0_payload = {"status": "UNSUPPORTED"}
    monkeypatch.setattr(ev, "s0_identity_payload", lambda _s0: s0_payload)
    # a non-rho model keeps the identity it had before Plan D Task 5 (no rho_nom_clamp key), by hand
    old = {
        "winning_family": rep.winning_family,
        "service_model": {"family": win.family, "weights_fixed": [float(w) for w in win.weights_fixed],
                          "weights_natural": [float(w) for w in win.weights_natural],
                          "dispersion": float(win.dispersion),
                          "empirical_samples": [float(s) for s in win.empirical_samples],
                          "uses_q_adm": bool(win.uses_q_adm), "task_classes": [str(t) for t in win.task_classes]},
        "length_model": {"weights": [float(w) for w in lm.weights], "feature_means": [float(m) for m in lm.feature_means],
                         "feature_stds": [float(s) for s in lm.feature_stds],
                         "task_classes": [str(t) for t in lm.task_classes], "converged": bool(lm.converged),
                         "iterations": int(lm.iterations)},
        "s0_identity": s0_payload,
    }
    expected = hashlib.sha256(json.dumps(old, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    assert compute_fitted_model_sha256(rep, lm, object()) == expected
    # a *_rho model: the per-model clamp (record 1 §5b) is part of the identity
    rho7 = dataclasses.replace(win, family="lognormal_rho", rho_nom_clamp=sm.RHO_NOM_CLAMP_BY_MODEL["main7b"])
    rho3 = dataclasses.replace(rho7, rho_nom_clamp=sm.RHO_NOM_CLAMP_BY_MODEL["external3b"])
    d7 = compute_fitted_model_sha256(dataclasses.replace(rep, winning_model=rho7), lm, object())
    d3 = compute_fitted_model_sha256(dataclasses.replace(rep, winning_model=rho3), lm, object())
    assert d7 != d3


# ------------------------------------------------------------------ the 7B v4 freeze (pipeline_v4)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("freeze")
    tree = build_dev_tree(root / "tree")
    fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    rows, _ = model_rows_v4(tree.campaign, tree.assets, splits=["TRAIN", "SELECTION"], plans=run_plans(tree.config))
    dev = pv4.dev_row_sets(rows, model_id="main7b", require_selection=True)
    final_plans = run_plans(FINAL_CONFIG)
    return tree, fit, dev, final_plans, root


def _contract(fit, **over):
    prov = fit.provenance
    body = {
        "status": "FROZEN_WP5", "K": 16, "k_origin": "CONFIGURED", "k_sensitivity": [12, 16],
        "max_supported_c_adm": 16, "max_supported_q_adm": None, "state_subset": ["c_adm"],
        "calibration_provenance": {
            "train_split_sha256": prov["train_split_sha256"],
            "selection_split_sha256": prov["selection_split_sha256"],
            "selection_run_ids": list(prov["selection_run_ids"]),
            "fitted_model_sha256": prov["fitted_model_sha256"],
            "capacity_workload_sha256": "c" * 64, "admission_receipt_schema": "paper1-admission-receipt-v1",
            "release_json_sha256": "d" * 64, "decision_record_sha256": "e" * 64,
        },
    }
    body.update(over)
    body["contract_sha256"] = wp5_contract.compute_contract_sha256(body)
    return body


def _hashes(final_plans, model_id="main7b"):
    return {rid: "a" * 64 for rid, p in final_plans.items()
            if plan_field(p, "split") == "FINAL" and plan_field(p, "model_id") == model_id}


def _freeze(world, **over):
    _tree, fit, dev, final_plans, _root = world
    kw = {"q1_state_contract": _contract(fit), "final_schedule_hashes": _hashes(final_plans),
          "final_plans": final_plans, "h1b": None, "train_rho_rows": list(dev.train_rho)}
    kw.update(over)
    return pv4.freeze_v4(kw.pop("fit", fit), **kw)


def test_v4_block_fields(world):
    _tree, fit, _dev, final_plans, _root = world
    assert fit.selection_report.winning_family.endswith("_rho")  # the fixture's law has a ln rho effect
    man = _freeze(world)
    b = pv4.v4_block(man)
    assert b["family_set"] == list(pv4.FAMILIES_V4) and b["rho_fit_rows"] == "OPEN-DEV TRAIN"
    assert len(b["mu_hat_used"]) == 16 and b["mu_hat_status"] == fit.mu_hat["estimate"]["status"]
    assert b["d0_s"] == fit.d0_s == sm.primary_deadline_s(man.freeze_context.evaluation_policy)
    assert b["d0_definition"] == sm.PRIMARY_DEADLINE_DEFINITION
    assert b["lambda_cap_rps"] == fit.lambda_cap_rps
    assert b["h1b"] == {"status": "NOT_RECORDED"}
    assert b["b4_fallback_rows_by_family"] == fit.b4_fallback_rows_by_family
    assert b["wp5_status"]["status"] == "FROZEN_WP5"
    assert b["wp5_status"]["contract_sha256"] == _contract(fit)["contract_sha256"]
    info_sha = hashlib.sha256(pv4._canonical_bytes_of(pv4._dev_fit_payload(fit))).hexdigest()
    assert b["dev_fit_sha256"] == info_sha
    qp = man.freeze_context.evaluation_policy["queue_policy"]
    e3_e6 = {rid for rid, p in final_plans.items()
             if plan_field(p, "model_id") == "main7b" and plan_field(p, "stage") in ("E3", "E6")}
    assert set(qp["final_schedule_sha256_by_run"]) == e3_e6
    assert qp["q1_state_contract"]["status"] == "FROZEN_WP5"
    # the *_rho winner is frozen with its per-model clamp (record 1 §5b), checked against train_rho
    assert man.service_model.rho_nom_clamp == sm.RHO_NOM_CLAMP_BY_MODEL["main7b"]
    assert man.baseline_service_model.family == "token_linear"
    assert man.freeze_context.selection_provenance == fit.provenance
    assert man.freeze_context.s0_identity == fit.s0_identity


def test_v4_block_mean_preservation_has_ratio_by_load(world):
    _tree, fit, _dev, _plans, _root = world
    b = pv4.v4_block(_freeze(world))
    assert b["mean_preservation"] == fit.mean_preservation
    for fam, chk in b["mean_preservation"]["checks"].items():
        assert "ratio_by_load" in chk, fam


def test_v4_freeze_refusals(world):
    _tree, fit, dev, final_plans, _root = world
    with pytest.raises(ValueError, match="q1_state_contract"):
        _freeze(world, q1_state_contract={"status": "PENDING"})
    with pytest.raises(ValueError, match="reason"):
        _freeze(world, q1_state_contract={"status": "UNSUPPORTED"})
    with pytest.raises(ValueError, match="K"):
        _freeze(world, q1_state_contract=_contract(fit, K=0))
    # a FROZEN_WP5 contract calibrated on another fit
    with pytest.raises(ValueError, match="calibration_provenance"):
        _freeze(world, q1_state_contract=_contract(fit, calibration_provenance={
            **_contract(fit)["calibration_provenance"], "fitted_model_sha256": "f" * 64}))
    # schedule hashes: exactly the FINAL runs of this model (E3, E6 for 7B)
    h = _hashes(final_plans)
    with pytest.raises(ValueError, match="final_schedule_hashes"):
        _freeze(world, final_schedule_hashes={**h, **_hashes(final_plans, "external3b")})
    with pytest.raises(ValueError, match="final_schedule_hashes"):
        _freeze(world, final_schedule_hashes=dict(list(h.items())[1:]))
    # a *_rho winner needs its train_rho rows, the very rows of the DEV fit
    with pytest.raises(ValueError, match="train_rho"):
        _freeze(world, train_rho_rows=None)
    with pytest.raises(ValueError, match="train_rho"):
        _freeze(world, train_rho_rows=list(dev.train_rho)[1:])
    # a fit whose selection report was removed but which still carries S0 is not a no-eligible-kernel
    # fit (reviewer ruling 2026-12-08 Q30 / F6: the true no-kernel freeze is tested in
    # test_pipeline_v4_no_kernel.py; it is no longer refused)
    with pytest.raises(ValueError, match="no eligible kernel"):
        _freeze(world, fit=dataclasses.replace(fit, selection_report=None),
                q1_state_contract={"status": "UNSUPPORTED", "reason": "no eligible kernel"}, train_rho_rows=None)


def test_v4_freeze_unsupported_contract(world):
    man = _freeze(world, q1_state_contract={"status": "UNSUPPORTED", "reason": "G3 FAIL"},
                  h1b={"status": "PASS", "source": "fixture"})
    b = pv4.v4_block(man)
    assert b["wp5_status"] == {"status": "UNSUPPORTED", "reason": "G3 FAIL"}
    assert b["h1b"] == {"status": "PASS", "source": "fixture"}


def test_g5_pass_after_freeze_input_any_time():  # §6D.12 item 4 lapsed: no clock in the freeze
    params = inspect.signature(pv4.freeze_v4).parameters
    assert not any("deadline" in p or "clock" in p or "time" in p for p in params)


def test_v4_block_refuses_a_tampered_or_missing_block(world):
    man = _freeze(world)
    pol = dict(man.freeze_context.evaluation_policy)
    pol.pop(pv4.V4_BLOCK_KEY)
    bare = dataclasses.replace(man, freeze_context=dataclasses.replace(man.freeze_context, evaluation_policy=pol))
    with pytest.raises(ValueError, match="v4"):
        pv4.v4_block(bare)
    bad = {**man.freeze_context.evaluation_policy[pv4.V4_BLOCK_KEY], "rho_fit_rows": "CL-MIX1 TRAIN"}
    pol2 = {**man.freeze_context.evaluation_policy, pv4.V4_BLOCK_KEY: bad}
    tampered = dataclasses.replace(man, freeze_context=dataclasses.replace(man.freeze_context, evaluation_policy=pol2))
    with pytest.raises(ValueError, match="rho_fit_rows"):
        pv4.v4_block(tampered)


def test_v4_freeze_bundle_round_trip_and_g5_status(world, tmp_path):
    man = _freeze(world)
    st = {**pv4.g5_not_evaluated_status("x"), "outcome": "INCONCLUSIVE", "adequacy_decision": "INCONCLUSIVE",
          "report_sha256": "a" * 64, "failing_sub_gates": ["c:p99=INCONCLUSIVE"],
          "table3_g5_status": "G5 INCONCLUSIVE (c:p99=INCONCLUSIVE)",
          "caption_g5_status": "G5 INCONCLUSIVE (c:p99=INCONCLUSIVE)", "adequacy_claim_allowed": False}
    info = pv4.write_v4_freeze_bundle(man, tmp_path / "m7", sealed_final_inventory_sha256=SEALED, g5_diagnostic=st)
    r = sm.read_verified_freeze_receipt(info["receipt_path"], expected_receipt_sha256=info["receipt_sha256"])
    assert r["schema_version"] == "paper1-model-freeze-receipt-v2"
    assert r["sealed_final_inventory_sha256"] == SEALED and r["parent_manifest_sha256"] is None
    assert r["g5_diagnostic"] == st
    loaded, sha = sm.load_frozen_model_bundle(info["manifest_path"], info["receipt_path"],
                                              expected_receipt_sha256=info["receipt_sha256"])
    assert sha == man.manifest_sha256 and pv4.v4_block(loaded) == pv4.v4_block(man)
    assert loaded.service_model.rho_nom_clamp == sm.RHO_NOM_CLAMP_BY_MODEL["main7b"]
    # refusals: digest missing / not hex64; G5 status missing; G5 never computed on a FROZEN_WP5 freeze
    for bad in (None, "xyz", "AB" * 32):
        with pytest.raises(ValueError, match="sealed_final_inventory_sha256"):
            pv4.write_v4_freeze_bundle(man, tmp_path / "b", sealed_final_inventory_sha256=bad, g5_diagnostic=st)
    with pytest.raises(TypeError, match="g5_diagnostic"):
        pv4.write_v4_freeze_bundle(man, tmp_path / "b", sealed_final_inventory_sha256=SEALED, g5_diagnostic=None)
    with pytest.raises(ValueError, match="G5"):
        pv4.write_v4_freeze_bundle(man, tmp_path / "b", sealed_final_inventory_sha256=SEALED,
                                   g5_diagnostic=pv4.g5_not_evaluated_status("not run"))
    assert not (tmp_path / "b").exists()
    # an UNSUPPORTED freeze carries G5 NOT_EVALUATED only
    un = _freeze(world, q1_state_contract={"status": "UNSUPPORTED", "reason": "G3 FAIL"})
    with pytest.raises(ValueError, match="G5"):
        pv4.write_v4_freeze_bundle(un, tmp_path / "u0", sealed_final_inventory_sha256=SEALED, g5_diagnostic=st)
    ok = pv4.write_v4_freeze_bundle(un, tmp_path / "u1", sealed_final_inventory_sha256=SEALED,
                                    g5_diagnostic=pv4.g5_not_evaluated_status("WP5 not frozen: G3 FAIL"))
    assert ok["receipt"]["g5_diagnostic"]["outcome"] == "NOT_EVALUATED"


def test_code_hash_equals_receipt_source_inventory(world, tmp_path):
    """Plan D Task 7: the analysis code hash is the v2 receipt's source_inventory_sha256."""
    man = _freeze(world, q1_state_contract={"status": "UNSUPPORTED", "reason": "G3 FAIL"})
    info = pv4.write_v4_freeze_bundle(man, tmp_path / "b", sealed_final_inventory_sha256=SEALED,
                                      g5_diagnostic=pv4.g5_not_evaluated_status("WP5 not frozen: G3 FAIL"))
    code_hash = pv4.analysis_code_hash()
    assert len(code_hash) == 64 and int(code_hash, 16) >= 0
    assert info["receipt"]["source_inventory_sha256"] == code_hash
