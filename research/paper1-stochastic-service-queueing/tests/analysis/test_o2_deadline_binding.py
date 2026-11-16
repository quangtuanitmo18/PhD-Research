"""O2 wiring beyond the reproducers (deadline-grid binding record §3): the recorded deadline
source in the freeze context, and the check at FINAL freeze verification. Synthetic data only."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.main.length_model import AnalysisContract
from analysis.main.service_model import ManifestIntegrityError
from tests.analysis.t8_fixtures import make_t8_freeze_context, make_t8_selection_fixture

GRID_MS = (500.0, 1000.0, 2000.0)  # / 1000.0 -> (0.5, 1.0, 2.0), the t8 fixture deadlines
OTHER_MS = (700.0, 1900.0, 2300.25)
FREEZE_SHA = "f" * 64


def _source(grid=GRID_MS, model="main7b", sha=FREEZE_SHA):
    return {"model_id": model, "deadline_grid_ms": list(grid), "scenario_freeze_sha256": sha}


def test_policy_records_a_matching_deadline_source():
    deadlines = sm.deadlines_s_from_calibration_grid_ms(GRID_MS)
    pol = sm.build_t10_evaluation_policy(deadlines_s=deadlines, deadline_source=_source())
    assert pol["deadline_source"] == _source()
    assert pol["deadlines_s"] == [0.5, 1.0, 2.0]


@pytest.mark.parametrize(
    "deadlines",
    [(0.5, 1.0, 2.0, 4.0), (500.0, 1000.0, 2000.0), sm.deadlines_s_from_calibration_grid_ms(OTHER_MS)],
)
def test_policy_refuses_deadlines_that_do_not_match_the_source(deadlines):
    with pytest.raises(ManifestIntegrityError):
        sm.build_t10_evaluation_policy(deadlines_s=deadlines, deadline_source=_source())


def test_policy_refuses_a_malformed_source():
    with pytest.raises(ManifestIntegrityError):
        sm.build_t10_evaluation_policy(deadlines_s=(0.5, 1.0, 2.0), deadline_source={"model_id": "main7b"})
    with pytest.raises(ManifestIntegrityError):
        sm.build_t10_evaluation_policy(deadlines_s=(0.5, 1.0, 2.0), deadline_source=_source(sha="xyz"))


@pytest.fixture(scope="module")
def frozen(tmp_path_factory):
    train, selection, length_model = make_t8_selection_fixture()
    contract = AnalysisContract()
    sel = sm.select_service_family(train, selection, families=("lognormal",), contract=contract,
                                   length_model=length_model)
    ctx = make_t8_freeze_context(train, selection, service_contract=contract, length_contract=contract)
    policy = {**ctx.evaluation_policy, "deadline_source": _source()}
    ctx = dataclasses.replace(ctx, evaluation_policy=policy)
    manifest = sm.freeze_models({"length": length_model, "service": sel.winning_model}, sel, freeze_context=ctx)
    out = sm.write_frozen_model_bundle(manifest, tmp_path_factory.mktemp("o2") / "frozen")
    return (train, selection, length_model, sel, ctx), out


def test_freeze_refuses_a_tampered_deadline_source(frozen):
    (_train, _selection, length_model, sel, ctx), _out = frozen
    bad = dataclasses.replace(ctx, evaluation_policy={**ctx.evaluation_policy, "deadline_source": _source(OTHER_MS)})
    with pytest.raises(ManifestIntegrityError):
        sm.freeze_models({"length": length_model, "service": sel.winning_model}, sel, freeze_context=bad)


def _verify(out, **kw):
    from paper1.nvidia_evidence import verify_final_model_freeze_bundle

    return verify_final_model_freeze_bundle(
        manifest_path=Path(out["manifest_path"]), receipt_path=Path(out["receipt_path"]),
        expected_receipt_sha256=str(out["receipt_sha256"]), **kw,
    )


def _deadline_reason(fn) -> str | None:
    try:
        fn()
    except ValueError as exc:
        return str(exc)
    return None


def test_final_verification_accepts_the_campaign_grid(frozen):
    _ctx, out = frozen
    msg = _deadline_reason(lambda: _verify(out, expected_deadline_grids_ms={"main7b": GRID_MS},
                                           deadline_model_id="main7b"))
    # other provenance checks may apply to the synthetic bundle; the deadline binding must not be the reason
    assert msg is None or "deadline" not in msg.lower()


@pytest.mark.parametrize(
    ("grids", "model"),
    [
        ({"main7b": tuple(v / 1000.0 for v in GRID_MS)}, "main7b"),  # grid left in seconds / ms mix-up
        ({"main7b": OTHER_MS, "external3b": GRID_MS}, "main7b"),  # the other model's grid
        ({"external3b": GRID_MS}, "main7b"),  # no grid for the model
        ({"main7b": GRID_MS}, "external3b"),  # wrong model for the recorded source
    ],
)
def test_final_verification_refuses_unbound_deadlines(frozen, grids, model):
    _ctx, out = frozen
    if model == "external3b":
        grids = {**grids, "external3b": GRID_MS}
    msg = _deadline_reason(lambda: _verify(out, expected_deadline_grids_ms=grids, deadline_model_id=model))
    assert msg is not None and ("deadline" in msg.lower() or "grid" in msg.lower())


def test_final_verification_needs_grids_and_model_together(frozen):
    _ctx, out = frozen
    with pytest.raises(ValueError, match="go together"):
        _verify(out, expected_deadline_grids_ms={"main7b": GRID_MS})


def _ctx_with(source, deadlines=(0.5, 1.0, 2.0)):
    return {"evaluation_policy": {"deadlines_s": list(deadlines), "deadline_source": source}}


def test_deadline_source_of_another_scenario_freeze_is_provenance_only():
    """The source records the DEVELOPMENT freeze; FINAL has its own freeze file (t11 three-phase)."""
    from paper1.nvidia_evidence import _verify_frozen_deadlines

    _verify_frozen_deadlines(_ctx_with(_source(sha="e" * 64)), expected_deadline_grids_ms={"main7b": GRID_MS},
                             deadline_model_id="main7b")


@pytest.mark.parametrize("bad_grid", [OTHER_MS, GRID_MS[:2], "500,1000,2000"])
def test_deadline_source_grid_must_equal_the_campaign_grid(bad_grid):
    from paper1.nvidia_evidence import _verify_frozen_deadlines

    src = {**_source(), "deadline_grid_ms": bad_grid if isinstance(bad_grid, str) else list(bad_grid)}
    with pytest.raises(ValueError, match="deadline_grid_ms"):
        _verify_frozen_deadlines(_ctx_with(src), expected_deadline_grids_ms={"main7b": GRID_MS},
                                 deadline_model_id="main7b")
