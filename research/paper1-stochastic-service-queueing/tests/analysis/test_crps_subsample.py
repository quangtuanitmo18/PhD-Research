"""D-R5 option b3 (crps-runtime record section 5, signed 2026-11-14): the online CRPS is scored on
at most 500 hash-ranked rows per run; oracle CRPS and queue predictions keep every row. Synthetic
data only."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json

import pytest

import analysis.main.probability_scores as ps
from analysis.main.probability_scores import (
    crps_subsample_block,
    crps_subsample_interval,
    crps_subsample_mean,
    crps_subsample_request_ids,
)


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv(ps.CRPS_WORKERS_ENV, raising=False)
    monkeypatch.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)


def test_signed_constants():
    assert ps.CRPS_SUBSAMPLE_TAG == "paper1-dr5-crps-subsample-v1"
    assert ps.CRPS_SUBSAMPLE_MAX_ROWS_PER_RUN == 500
    assert ps.CRPS_SUBSAMPLE_BOOTSTRAP_REPLICATES == 2000
    assert ps.CRPS_SUBSAMPLE_INTERVAL_LEVEL == 0.95


def test_runs_at_or_below_the_limit_use_every_row():
    assert crps_subsample_request_ids("r", [f"q{i}" for i in range(500)]) is None
    assert crps_subsample_request_ids("r", [None, None]) is None  # ids not needed


def test_selection_is_the_smallest_sha256_of_tag_run_request():
    ids = [f"req-{i:04d}" for i in range(501)]
    kept = crps_subsample_request_ids("run-A", ids)
    assert kept is not None and len(kept) == 500
    digest = lambda rid: hashlib.sha256(f"paper1-dr5-crps-subsample-v1|run-A|{rid}".encode()).hexdigest()
    assert kept == frozenset(sorted(ids, key=digest)[:500])
    assert max(ids, key=digest) not in kept


def test_selection_ignores_row_order_and_depends_on_run_id():
    ids = [f"req-{i:04d}" for i in range(40)]
    a = crps_subsample_request_ids("run-A", ids, max_rows=10)
    assert a == crps_subsample_request_ids("run-A", list(reversed(ids)), max_rows=10)
    assert a != crps_subsample_request_ids("run-B", ids, max_rows=10)


@pytest.mark.parametrize("bad", [None, "", 7])
def test_subsampled_run_needs_string_request_ids(bad):
    with pytest.raises(ValueError, match="non-empty string request_id"):
        crps_subsample_request_ids("r", ["a", "b", bad], max_rows=2)


def test_subsampled_run_needs_unique_request_ids():
    with pytest.raises(ValueError, match="not unique"):
        crps_subsample_request_ids("r", ["a", "b", "a"], max_rows=2)


def test_weighted_mean_of_run_means():
    vals = {"a": [1.0, 3.0], "b": [10.0]}
    assert crps_subsample_mean(vals, {"a": 1.0, "b": 1.0}) == 6.0
    assert crps_subsample_mean(vals, {"a": 3.0, "b": 1.0}) == 4.0
    with pytest.raises(ValueError):
        crps_subsample_mean({"a": []}, {"a": 1.0})


def test_interval_is_deterministic_and_brackets_the_point():
    vals = {"a": [0.1 + 0.01 * i for i in range(50)], "b": [0.4 + 0.02 * i for i in range(30)]}
    w = {"a": 2000.0, "b": 10000.0}
    one = crps_subsample_interval(vals, w, label="t")
    assert one == crps_subsample_interval(copy.deepcopy(vals), w, label="t")
    assert one["replicates"] == 2000 and one["level"] == 0.95
    assert one["method"] == "WITHIN_RUN_ROW_BOOTSTRAP_PERCENTILE"
    assert one["lower_s"] < one["point_s"] < one["upper_s"]
    assert one["point_s"] == crps_subsample_mean(vals, w)
    assert crps_subsample_interval(vals, w, label="other")["seed_hex"] != one["seed_hex"]


def test_interval_of_constant_rows_has_zero_width():
    out = crps_subsample_interval({"a": [0.5] * 20}, {"a": 1.0}, label="c")
    assert out["lower_s"] == out["upper_s"] == out["point_s"] == 0.5


def test_block_states_rows_scored_and_eligible():
    blk = crps_subsample_block({"a": [0.1, 0.2]}, {"a": 9}, {"a": 9.0}, label="b")
    assert blk["rule"] == "paper1-dr5-crps-subsample-v1"
    assert blk["max_rows_per_run"] == 500
    assert blk["rows_scored_by_run"] == {"a": 2}
    assert blk["rows_eligible_by_run"] == {"a": 9}


def _chain(monkeypatch, limit: int | None):
    from analysis.rehearsal import pipeline as pl

    if limit is not None:
        monkeypatch.setattr(ps, "CRPS_SUBSAMPLE_MAX_ROWS_PER_RUN", limit)
    cfg = dataclasses.replace(pl.TINY, rows=(("MIX1", 0.75),), final_records=30, final_marks=((64, 32), (256, 128)),
                              selection_rows_per_e1_cell=12)
    chain = pl.run_chain(cfg)
    return chain.selection_report, chain.report


_ONLINE_CRPS_KEYS = {
    "mean_online_crps_s",
    "mean_b0_online_crps_s",
    "online_crps_subsample",
    "b0_online_crps_subsample",
}


def _strip_online_crps(obj):
    if isinstance(obj, dict):
        return {k: _strip_online_crps(v) for k, v in obj.items() if k not in _ONLINE_CRPS_KEYS}
    if isinstance(obj, (list, tuple)):
        return [_strip_online_crps(v) for v in obj]
    return obj


def test_chain_below_the_limit_reports_no_subsample(monkeypatch):
    sel, rep = _chain(monkeypatch, None)
    assert "online_crps_subsample" not in json.dumps(rep.strata, default=str)
    assert all("online_crps_subsample" not in d for d in sel.numerical_diagnostics_by_family.values())


def test_chain_with_subsample_changes_only_the_online_crps(monkeypatch):
    sel_full, rep_full = _chain(monkeypatch, None)
    sel_sub, rep_sub = _chain(monkeypatch, 10)

    dump = lambda r: json.dumps(_strip_online_crps(json.loads(json.dumps(r.strata, default=str))), sort_keys=True)
    assert dump(rep_sub) == dump(rep_full)  # oracle CRPS, queue, tail and deadline entries unchanged

    seen = 0
    for stratum_full, stratum_sub in zip(rep_full.strata.values(), rep_sub.strata.values(), strict=True):
        se_full, se_sub = stratum_full["service_evaluation"], stratum_sub["service_evaluation"]
        blk = se_sub["online_crps_subsample"]
        assert set(blk["rows_scored_by_run"].values()) == {10}
        assert all(n > 10 for n in blk["rows_eligible_by_run"].values())
        iv = blk["interval"]
        assert iv["lower_s"] <= se_sub["mean_online_crps_s"] <= iv["upper_s"]
        assert iv["point_s"] == se_sub["mean_online_crps_s"]
        assert se_sub["mean_online_crps_s"] != se_full["mean_online_crps_s"]
        assert se_sub["mean_oracle_crps_s"] == se_full["mean_oracle_crps_s"]
        if se_sub.get("b0_status") == "FROZEN":
            assert set(se_sub["b0_online_crps_subsample"]["rows_scored_by_run"].values()) == {10}
        seen += 1
    assert seen >= 1

    assert dict(sel_sub.per_run_crps_by_family) != dict(sel_full.per_run_crps_by_family)
    for fam, diag in sel_sub.numerical_diagnostics_by_family.items():
        blk = diag["online_crps_subsample"]
        assert max(blk["rows_scored_by_run"].values()) == 10
        iv = blk["interval"]
        assert iv["lower_s"] <= sel_sub.mean_crps_by_family[fam] <= iv["upper_s"]
