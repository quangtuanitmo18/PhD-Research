"""Descriptive b4 vs current cross-check tool (b4 record section 8 point 4). Synthetic rows only."""

from __future__ import annotations

import random

import pytest

import analysis.main.probability_scores as ps
import analysis.main.service_model as sm
import analysis.preregistered.crps_b4_crosscheck as xc
from analysis.main.length_model import (
    FinalSplitLeakageError,
    SplitIsolationError,
    fit_length,
    v4_contract,
)
from analysis.preregistered.crps_b4_crosscheck import crps_b4_crosscheck
from tests.analysis.test_v4_feature_sets import _service_rows


@pytest.fixture(scope="module")
def fitted():
    cfg = v4_contract()
    train = _service_rows("TRAIN", 4, 300, 31, sigma=0.03)
    sel = _service_rows("SELECTION", 3, 8, 32, sigma=0.03)
    lm = fit_length(train, cfg)
    model = sm.fit_service(train, "lognormal", cfg)
    return model, lm, sel


def test_refuses_non_selection_rows(fitted):
    model, lm, sel = fitted
    final = [{**r, "split": "FINAL"} for r in sel]
    train = [{**r, "split": "TRAIN"} for r in sel]
    with pytest.raises(FinalSplitLeakageError):
        crps_b4_crosscheck(model, lm, final, max_rows=3)
    with pytest.raises(SplitIsolationError):
        crps_b4_crosscheck(model, lm, train, max_rows=3)


def test_row_choice_is_hash_ranked_and_order_free(fitted):
    model, lm, sel = fitted
    shuffled = list(sel)
    random.Random(5).shuffle(shuffled)
    a = crps_b4_crosscheck(model, lm, sel, max_rows=6)
    b = crps_b4_crosscheck(model, lm, shuffled, max_rows=6)
    ids = [(r["run_id"], r["request_id"]) for r in a["rows"]]
    assert ids == [(r["run_id"], r["request_id"]) for r in b["rows"]]
    ranks = [ps.crps_subsample_rank(*i) for i in ids]
    assert ranks == sorted(ranks)
    expected = sorted(sel, key=lambda r: ps.crps_subsample_rank(r["run_id"], r["request_id"]))[:6]
    assert ids == [(r["run_id"], r["request_id"]) for r in expected]


def test_reports_largest_difference_and_never_selects(fitted):
    model, lm, sel = fitted
    out = crps_b4_crosscheck(model, lm, sel, max_rows=5)
    assert out["schema_version"] == "paper1-crps-b4-crosscheck-v2"
    assert out["family"] == "lognormal"
    assert len(out["rows"]) == 5 and out["changes_selection"] is False
    assert out["values_of_record"] == "b4"
    assert out["max_abs_diff_s"] == max(r["abs_diff_s"] for r in out["rows"])
    for r in out["rows"]:
        assert r["current_error"] is None and r["b4_error"] is None
        assert r["abs_diff_s"] == abs(r["b4_value_s"] - r["current_value_s"])


def test_current_routine_error_is_recorded_not_raised(fitted, monkeypatch):
    model, lm, sel = fitted

    def boom(*a, **k):
        raise ps.CrpsNumericalError("forced for the test")

    monkeypatch.setattr(ps, "crps_mixture", boom)
    out = crps_b4_crosscheck(model, lm, sel, max_rows=3)
    assert len(out["rows"]) == 3
    for r in out["rows"]:
        assert r["current_value_s"] is None and r["abs_diff_s"] is None
        assert "forced for the test" in r["current_error"]
    assert out["max_abs_diff_s"] is None


def _dispatch_b4(model, lm, row):
    """The production value of record for one SELECTION row (crps_mixture_dispatch under b4)."""
    x = {"input_tokens": int(row["input_tokens"]),
         "task_class": str(row.get("task_class", sm.default_task_class(model.task_classes))),
         "generation_mode": str(row.get("generation_mode", "NATURAL_EOS"))}
    if sm.family_parts(model.family)[1]:
        x["rho_target"] = row.get("rho_target")
    z = {"c_adm": int(row["c_adm"]), "q_adm": int(row.get("q_adm", 0))}
    specs, probs = sm.online_mixture_components(model, lm, x, z, int(row["output_max_tokens"]))
    return specs, probs, ps.crps_mixture_dispatch(
        specs, probs, float(row["service_s"]), for_selection=True,
        implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)


def test_b4_side_matches_the_production_dispatch(fitted):
    model, lm, sel = fitted
    out = crps_b4_crosscheck(model, lm, sel, max_rows=4)
    by_id = {(r["run_id"], r["request_id"]): r for r in sel}
    for r in out["rows"]:
        _, _, ref = _dispatch_b4(model, lm, by_id[(r["run_id"], r["request_id"])])
        assert r["b4_value_s"] == ref.value_s
        assert r["b4_error_estimate_s"] == ref.error_estimate_s
        assert r["routine_id"] == ref.routine_id == ps.CRPS_ROUTINE_B4


def test_one_component_row_uses_the_current_closed_form(fitted, monkeypatch):
    """A one-component online mixture (as for FIXED_LENGTH rows) is not covered by b4: the value of
    record is the current routine's, routine id "current", difference zero."""
    model, lm, sel = fitted
    real = sm.online_mixture_components

    def one_component(*a, **k):
        specs, probs = real(*a, **k)
        best = max(range(len(probs)), key=lambda i: probs[i])
        return (specs[best],), (1.0,)

    monkeypatch.setattr(xc, "online_mixture_components", one_component)
    out = crps_b4_crosscheck(model, lm, sel, max_rows=3)
    for r in out["rows"]:
        assert r["routine_id"] == ps.CRPS_ROUTINE_CURRENT and r["b4_error"] is None
        assert r["b4_value_s"] == r["current_value_s"] and r["abs_diff_s"] == 0.0


def test_b4_failure_falls_back_with_its_routine_id(fitted, monkeypatch):
    model, lm, sel = fitted

    def boom(*a, **k):
        raise ps.B4BudgetExceeded("forced for the test")

    monkeypatch.setattr(ps, "crps_b4", boom)
    out = crps_b4_crosscheck(model, lm, sel, max_rows=3)
    for r in out["rows"]:
        assert r["routine_id"] == ps.CRPS_ROUTINE_FALLBACK and r["b4_error"] is None
        assert r["b4_value_s"] == r["current_value_s"]


def test_b4_side_error_is_recorded_not_raised(fitted, monkeypatch):
    model, lm, sel = fitted

    def boom(*a, **k):
        raise ps.CrpsNumericalError("forced b4-side failure")

    monkeypatch.setattr(ps, "crps_mixture_dispatch", boom)
    out = crps_b4_crosscheck(model, lm, sel, max_rows=3)
    assert len(out["rows"]) == 3
    for r in out["rows"]:
        assert "forced b4-side failure" in r["b4_error"]
        assert r["b4_value_s"] is None and r["b4_error_estimate_s"] is None and r["routine_id"] is None
        assert r["current_error"] is None and r["current_value_s"] is not None
        assert r["abs_diff_s"] is None
    assert out["max_abs_diff_s"] is None
