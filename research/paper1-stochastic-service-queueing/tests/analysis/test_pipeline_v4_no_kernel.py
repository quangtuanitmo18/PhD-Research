"""F6: the v4 freeze with no eligible kernel (reviewer ruling 2026-12-08 (third) Q30).

Record 2 of 2026-12-07 §1.1 (step 3 of ``select_service_family_v4`` = no eligible kernel = no M3):
``freeze_v4`` freezes no M3 model and does not refuse the freeze; M3 = UNSUPPORTED_NO_ELIGIBLE_KERNEL;
H2, RQ3, e_spec/e_cond, G5 and H3 are NOT_EVALUATED with a reason; the length model and B0 are frozen
beside the L1 / L1-const inputs (mu-hat, lambda-hat_cap, deadline grid, d0). Plan D Task 5 sentence
fixed under the same ruling. Synthetic DEV tree and fixture digests only; no FINAL or sealed-final data.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.main import pipeline_v4 as pv4
from tests.analysis.test_pipeline_v4_freeze import (  # noqa: F401  (module fixture)
    _contract,
    _hashes,
    world,
)

SEALED = "ab" * 32  # fixture digest, not a sealed-final inventory
UNSUPPORTED_NK = {"status": "UNSUPPORTED", "reason": "UNSUPPORTED_NO_ELIGIBLE_KERNEL (wp5_decision)"}


@pytest.fixture(scope="module")
def nk_fit(world):  # noqa: F811
    tree = world[0]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})
        fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config)
    assert fit.selection_report is None and fit.s0_identity is None
    return fit


def _nk_freeze(world, fit, **over):  # noqa: F811
    final_plans = world[3]
    kw = {"q1_state_contract": UNSUPPORTED_NK, "final_schedule_hashes": _hashes(final_plans),
          "final_plans": final_plans, "h1b": None}
    kw.update(over)
    return pv4.freeze_v4(fit, **kw)


def test_no_eligible_kernel_freezes_no_m3(world, nk_fit):  # noqa: F811
    man = _nk_freeze(world, nk_fit)
    sm.verify_model_manifest(man, man.manifest_sha256)
    assert man.service_model is None and man.selection_report is None and man.winning_family is None
    assert dict(man.mean_crps_by_family) == {}
    assert man.baseline_service_model == nk_fit.baseline and man.length_model == nk_fit.length_model
    assert man.freeze_context.s0_identity == {"status": sm.NO_KERNEL_S0_STATUS, "reason": nk_fit.s0_status}
    qp = man.freeze_context.evaluation_policy["queue_policy"]
    assert qp["q1_state_contract"] == UNSUPPORTED_NK
    b = pv4.v4_block(man)
    assert b["wp5_status"] == UNSUPPORTED_NK
    m3 = b["m3_status"]
    assert m3["status"] == pv4.M3_NO_ELIGIBLE_KERNEL
    assert m3["kernel_status"] == nk_fit.mean_preservation["kernel_status"]
    assert set(m3["not_evaluated"]) == {"H2", "RQ3", "e_spec_e_cond", "G5", "H3"}
    # every L1 / L1-const input is frozen as fitted
    assert b["d0_s"] == nk_fit.d0_s and b["lambda_cap_rps"] == nk_fit.lambda_cap_rps
    assert man.freeze_context.evaluation_policy["deadlines_s"] == list(nk_fit.deadlines_s)


def test_no_eligible_kernel_bundle_round_trip(world, nk_fit, tmp_path):  # noqa: F811
    man = _nk_freeze(world, nk_fit)
    st = pv4.g5_not_evaluated_status(pv4.M3_NO_ELIGIBLE_KERNEL)
    info = pv4.write_v4_freeze_bundle(man, tmp_path / "nk", sealed_final_inventory_sha256=SEALED, g5_diagnostic=st)
    r = sm.read_verified_freeze_receipt(info["receipt_path"], expected_receipt_sha256=info["receipt_sha256"])
    assert r["winning_family"] is None and r["crps_implementation_version"] is None
    assert r["g5_diagnostic"]["outcome"] == "NOT_EVALUATED"
    loaded, sha = sm.load_frozen_model_bundle(info["manifest_path"], info["receipt_path"],
                                              expected_receipt_sha256=info["receipt_sha256"])
    assert sha == man.manifest_sha256 and loaded == man
    body = json.loads(Path(info["manifest_path"]).read_text())
    assert body["service_model"] is None and body["selection_report"] is None


def test_no_eligible_kernel_freeze_refusals(world, nk_fit):  # noqa: F811
    _tree, fit, dev, _plans, _root = world
    # no FROZEN_WP5 contract without a kernel (G5 and WP5 need it)
    with pytest.raises(ValueError, match="no eligible kernel"):
        _nk_freeze(world, nk_fit, q1_state_contract=_contract(fit))
    with pytest.raises(ValueError, match="train_rho"):
        _nk_freeze(world, nk_fit, train_rho_rows=list(dev.train_rho))
    # a fit whose selection report was dropped but which carries S0 / a fitted-model digest is not a
    # no-eligible-kernel fit
    with pytest.raises(ValueError, match="no eligible kernel"):
        _nk_freeze(world, dataclasses.replace(fit, selection_report=None))


def test_no_kernel_manifest_tampering_refused(world, nk_fit):  # noqa: F811
    man = _nk_freeze(world, nk_fit)
    ctx = man.freeze_context
    for bad_s0 in ({"status": "FROZEN_S0"}, {"status": sm.NO_KERNEL_S0_STATUS, "reason": ""},
                   {"status": sm.NO_KERNEL_S0_STATUS, "reason": "x", "extra": 1}):
        tampered = dataclasses.replace(man, freeze_context=dataclasses.replace(ctx, s0_identity=bad_s0))
        with pytest.raises(sm.ManifestIntegrityError):
            sm.model_manifest_payload(tampered)
    with pytest.raises(sm.ManifestIntegrityError):
        sm.model_manifest_payload(dataclasses.replace(man, winning_family="lognormal"))
    with pytest.raises(sm.ManifestIntegrityError):
        sm.model_manifest_payload(dataclasses.replace(man, baseline_service_model=None))
    # a no-kernel manifest under a FROZEN_WP5 queue contract is refused
    pol = dict(ctx.evaluation_policy)
    pol["queue_policy"] = {**pol["queue_policy"], "q1_state_contract": _contract(world[1])}
    bad = dataclasses.replace(man, freeze_context=dataclasses.replace(ctx, evaluation_policy=pol))
    with pytest.raises(sm.ManifestIntegrityError, match="no eligible kernel"):
        sm.model_manifest_payload(bad)
