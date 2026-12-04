"""Descriptive b4 vs current cross-check tool (b4 record section 8 point 4). Synthetic rows only."""

from __future__ import annotations

import random

import pytest

import analysis.main.probability_scores as ps
import analysis.main.service_model as sm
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
    assert out["schema_version"] == "paper1-crps-b4-crosscheck-v1"
    assert out["family"] == "lognormal"
    assert len(out["rows"]) == 5 and out["changes_selection"] is False
    assert out["values_of_record"] == "b4"
    assert out["max_abs_diff_s"] == max(r["abs_diff_s"] for r in out["rows"])
    for r in out["rows"]:
        assert r["current_error"] is None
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
