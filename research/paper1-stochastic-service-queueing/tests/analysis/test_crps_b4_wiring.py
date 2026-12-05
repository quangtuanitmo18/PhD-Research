"""b4 CRPS wiring into selection and FINAL (b4 record sections 3, 7, 8.4): v4 selection scores with
b4 by default, the selection report counts routines and fallback rows per family, FINAL online CRPS
follows the frozen routine and reports routine and fallback counts per role, legacy selection and
FINAL reports are unchanged. Synthetic data only."""

from __future__ import annotations

import dataclasses
import functools
import json

import pytest

import analysis.main.probability_scores as ps
import analysis.main.service_model as sm
from analysis.main.length_model import fit_length, v4_contract
from tests.analysis.t8_fixtures import make_t8_selection_fixture
from tests.analysis.test_v4_feature_sets import _service_rows

FAMILIES = ("lognormal", "gamma", "weibull")
SEL_RUNS = 4  # the mean-preservation t interval needs at least the decision minimum of runs
SEL_PER_RUN = 8
N_SCORED_ROWS = SEL_RUNS * SEL_PER_RUN  # below the b3 cap of 500 rows per run: every row scored


@pytest.fixture(autouse=True)
def _no_env(monkeypatch):
    monkeypatch.delenv(ps.CRPS_WORKERS_ENV, raising=False)
    monkeypatch.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)


@pytest.fixture(scope="module")
def v4_data():
    cfg = v4_contract()
    # sigma = 0.03 keeps all three kernels inside the mean-preservation band (MEAN_ELIGIBLE path)
    train = _service_rows("TRAIN", 4, 300, 21, sigma=0.03)
    sel = _service_rows("SELECTION", SEL_RUNS, SEL_PER_RUN, 22, sigma=0.03)
    lm = fit_length(train, cfg)
    return cfg, train, sel, lm


def _select_v4(v4_data, **kw):
    cfg, train, sel, lm = v4_data
    report, _ = sm.select_service_family_v4(train, sel, families=FAMILIES, contract=cfg,
                                            length_model=lm, **kw)
    assert report is not None
    return report


def test_v4_selection_defaults_to_b4_and_counts_rows(v4_data):
    report = _select_v4(v4_data)
    assert report.crps_implementation_version == ps.CRPS_IMPLEMENTATION_VERSION_B4
    assert set(report.numerical_diagnostics_by_family) == set(report.mean_crps_by_family)
    for d in report.numerical_diagnostics_by_family.values():
        assert ps.B4_METHOD in d["methods"]
        assert set(d["crps_routine_counts"]) == {
            "b4", "current", "current_after_b4_fallback", "oracle_closed_form"}  # b4 record amendment A1.2 (signed 2026-12-05): oracle_closed_form label
        assert sum(d["crps_routine_counts"].values()) == N_SCORED_ROWS
        assert d["crps_routine_counts"]["b4"] == N_SCORED_ROWS
        assert d["crps_fallback_rows"] == 0 and d["crps_fallback_flagged"] is False
    payload = sm._selection_report_to_payload(report)
    assert payload["crps_implementation_version"] == ps.CRPS_IMPLEMENTATION_VERSION_B4
    back = sm._selection_report_from_payload(json.loads(json.dumps(payload)))
    assert back.numerical_diagnostics_by_family == report.numerical_diagnostics_by_family


def test_fallback_rows_are_counted_and_flagged(v4_data, monkeypatch):
    real_b4 = ps.crps_b4

    def fake_b4(components, probabilities, y_obs, **kw):
        if components[0].kind == "gamma":
            raise ps.B4BudgetExceeded("forced for the test")
        return real_b4(components, probabilities, y_obs, **kw)

    monkeypatch.setattr(ps, "crps_b4", fake_b4)
    report = _select_v4(v4_data)
    diag = report.numerical_diagnostics_by_family
    assert set(diag) == set(FAMILIES)
    assert diag["gamma"]["crps_fallback_rows"] == N_SCORED_ROWS
    assert diag["gamma"]["crps_fallback_flagged"] is True
    assert diag["gamma"]["crps_routine_counts"] == {
        "b4": 0, "current": 0, "current_after_b4_fallback": N_SCORED_ROWS,
        "oracle_closed_form": 0}  # b4 record amendment A1.2 (signed 2026-12-05): oracle_closed_form label
    assert ps.B4_METHOD not in diag["gamma"]["methods"]
    for fam in ("lognormal", "weibull"):
        assert diag[fam]["crps_fallback_rows"] == 0
        assert diag[fam]["crps_fallback_flagged"] is False


def test_b4_selection_parallel_equals_serial(v4_data, monkeypatch, tmp_path):
    serial = _select_v4(v4_data)
    monkeypatch.setenv(ps.CRPS_WORKERS_ENV, "3")
    monkeypatch.setenv(ps.CRPS_CACHE_DIR_ENV, str(tmp_path / "crps"))
    parallel = _select_v4(v4_data)
    assert dict(parallel.mean_crps_by_family) == dict(serial.mean_crps_by_family)
    assert dict(parallel.per_run_crps_by_family) == dict(serial.per_run_crps_by_family)
    assert parallel.numerical_diagnostics_by_family == serial.numerical_diagnostics_by_family
    assert (tmp_path / "crps" / "crps-results.jsonl").is_file()
    resumed = _select_v4(v4_data)  # second pass reads the resume store
    assert resumed.numerical_diagnostics_by_family == serial.numerical_diagnostics_by_family


def test_round6_retry_fires_for_b4_rows(v4_data, monkeypatch):
    calls = {"n": 0}

    def crosses_once(mean_val, err_val):
        calls["n"] += 1
        return calls["n"] == 1

    seen_caps: list[float] = []
    real_dispatch = sm.crps_mixture_dispatch

    def spy(components, probabilities, y_obs, **kw):
        seen_caps.append(kw["policy"].selection_abs_cap_s)
        assert kw["implementation"] == ps.CRPS_IMPLEMENTATION_VERSION_B4
        return real_dispatch(components, probabilities, y_obs, **kw)

    monkeypatch.setattr(sm, "_crosses_round6_boundary", crosses_once)
    monkeypatch.setattr(sm, "crps_mixture_dispatch", spy)
    report = _select_v4(v4_data)
    assert report is not None
    assert 1e-9 in seen_caps and 1e-8 in seen_caps
    assert seen_caps.count(1e-9) == N_SCORED_ROWS  # one retry batch, first family only


def _no_fit(*a, **k):
    raise AssertionError("fitted before the CRPS implementation was validated")


def test_v4_selection_unknown_crps_implementation_raises(v4_data, monkeypatch):
    cfg, train, sel, lm = v4_data
    monkeypatch.setattr(sm, "fit_service", _no_fit)
    with pytest.raises(ValueError, match="unknown CRPS implementation"):
        sm.select_service_family_v4(train, sel, families=FAMILIES, contract=cfg, length_model=lm,
                                    crps_implementation="paper1-crps-scorer-x")


def test_selection_unknown_crps_implementation_raises(monkeypatch):
    train, sel, lm = make_t8_selection_fixture()
    monkeypatch.setattr(sm, "fit_service", _no_fit)
    with pytest.raises(ValueError, match="unknown CRPS implementation"):
        sm.select_service_family(train, sel, families=("lognormal",), length_model=lm,
                                 crps_implementation="paper1-crps-scorer-x")


def test_v4_smearing_branch_scores_with_b4(v4_data, monkeypatch):
    """Force MEAN_ELIGIBLE_AFTER_SMEARING: the uncorrected checks fail, the corrected ones pass."""
    real_check = sm.mean_preservation_check
    calls = {"n": 0}

    def check(model, selection):
        calls["n"] += 1
        res = real_check(model, selection)
        return {**res, "eligible": calls["n"] > len(FAMILIES)}

    monkeypatch.setattr(sm, "mean_preservation_check", check)
    cfg, train, sel, lm = v4_data
    report, record = sm.select_service_family_v4(train, sel, families=FAMILIES, contract=cfg,
                                                 length_model=lm)
    assert record["status"] == sm.MEAN_ELIGIBLE_AFTER_SMEARING
    assert report is not None and report.scoring_mode == "ONLINE"
    assert report.crps_implementation_version == ps.CRPS_IMPLEMENTATION_VERSION_B4
    assert set(report.numerical_diagnostics_by_family) == set(FAMILIES)
    for d in report.numerical_diagnostics_by_family.values():
        assert set(d["crps_routine_counts"]) == {*ROUTINES, ps.CRPS_ROUTINE_ORACLE}  # b4 record amendment A1.2 (signed 2026-12-05): oracle_closed_form label
        assert sum(d["crps_routine_counts"].values()) == N_SCORED_ROWS


def test_legacy_selection_diag_keys_unchanged():
    train, sel, lm = make_t8_selection_fixture()
    report = sm.select_service_family(train, sel, families=("lognormal",), length_model=lm)
    assert report.crps_implementation_version == "paper1-crps-scorer-v2"
    assert set(report.numerical_diagnostics_by_family["lognormal"]) == {
        "methods", "max_error_estimate_s", "max_tail_bound_s", "total_evaluations", "converged",
        "policy_version"}


def test_payload_rejects_unknown_crps_implementation():
    train, sel, lm = make_t8_selection_fixture()
    report = sm.select_service_family(train, sel, families=("lognormal",), length_model=lm)
    bad = dataclasses.replace(report, crps_implementation_version="paper1-crps-scorer-x")
    with pytest.raises(sm.ManifestIntegrityError, match="crps_implementation_version"):
        sm._selection_report_to_payload(bad)
    payload = sm._selection_report_to_payload(report)
    with pytest.raises(sm.ManifestIntegrityError, match="crps_implementation_version"):
        sm._selection_report_from_payload({**payload, "crps_implementation_version": "x"})


def test_a1_oracle_rows_are_counted_as_oracle_closed_form():
    """b4 record amendment A1.2 (signed 2026-12-05): ORACLE-mode rows (closed form, no mixture) are
    counted as "oracle_closed_form", never as "current"; values are unchanged by the label."""
    train, sel, _lm = make_t8_selection_fixture()
    b4 = sm.select_service_family(train, sel, families=("lognormal",), length_model=None,
                                  crps_implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    v2 = sm.select_service_family(train, sel, families=("lognormal",), length_model=None)
    assert b4.scoring_mode == "ORACLE"
    counts = b4.numerical_diagnostics_by_family["lognormal"]["crps_routine_counts"]
    assert counts["current"] == 0 and counts["b4"] == 0 and counts["current_after_b4_fallback"] == 0
    assert counts["oracle_closed_form"] == len(sel)
    assert dict(b4.mean_crps_by_family) == dict(v2.mean_crps_by_family)


def test_a1_manifest_refuses_old_scorer_id():
    """b4 record amendment A1.2 (signed 2026-12-05): no manifest with the pre-A1 id was ever frozen;
    it is refused at load with a message naming the amendment."""
    train, sel, lm = make_t8_selection_fixture()
    report = sm.select_service_family(train, sel, families=("lognormal",), length_model=lm,
                                      crps_implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    payload = sm._selection_report_to_payload(report)
    assert payload["crps_implementation_version"] == "paper1-crps-scorer-v3-b4-r1"
    old = {**json.loads(json.dumps(payload)), "crps_implementation_version": "paper1-crps-scorer-v3-b4"}
    with pytest.raises(sm.ManifestIntegrityError, match="crps_implementation_version.*amendment A1"):
        sm._selection_report_from_payload(old)
    with pytest.raises(ValueError, match="unknown CRPS implementation.*amendment A1"):
        sm.select_service_family(train, sel, families=("lognormal",), length_model=lm,
                                 crps_implementation="paper1-crps-scorer-v3-b4")


def test_score_service_observation_passes_the_dispatch(v4_data):
    cfg, train, sel, lm = v4_data
    model = sm.fit_service(train, "lognormal", cfg)
    row = sel[0]
    b4 = sm.score_service_observation(model, row, length_model=lm,
                                      crps_implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4)
    assert b4.routine_id == ps.CRPS_ROUTINE_B4
    assert b4.method == ps.B4_METHOD
    default = sm.score_service_observation(model, row, length_model=lm)
    x = {"input_tokens": int(row["input_tokens"]), "task_class": "", "generation_mode": "NATURAL_EOS",
         "rho_target": row.get("rho_target")}
    specs, probs = sm.online_mixture_components(
        model, lm, {**x, "task_class": str(row.get("task_class", sm.default_task_class(model.task_classes)))},
        {"c_adm": int(row["c_adm"]), "q_adm": int(row.get("q_adm", 0))}, int(row["output_max_tokens"]))
    assert default == ps.crps_mixture(specs, probs, float(row["service_s"]), policy=ps.CrpsPolicy())
    assert default.routine_id == ps.CRPS_ROUTINE_CURRENT


# --- Task 6: FINAL online CRPS follows the frozen routine (b4 record sections 3, 8.4) ---------------

_ORIG_SELECT = sm.select_service_family
ROUTINES = (ps.CRPS_ROUTINE_B4, ps.CRPS_ROUTINE_CURRENT, ps.CRPS_ROUTINE_FALLBACK)


def _b4_chain(monkeypatch, *, b4: bool = True, fail_kind: str | None = None):
    """Rehearsal chain with selection (and so the frozen manifest) under the b4 id; analysis/rehearsal
    is not edited. ``fail_kind`` forces crps_b4 to fail for mixtures of that kernel kind."""
    from analysis.rehearsal import pipeline as pl

    if b4:
        monkeypatch.setattr(sm, "select_service_family", functools.partial(
            _ORIG_SELECT, crps_implementation=ps.CRPS_IMPLEMENTATION_VERSION_B4))
    if fail_kind is not None:
        real_b4 = ps.crps_b4

        def fake_b4(components, probabilities, y_obs, **kw):
            if components[0].kind == fail_kind:
                raise ps.B4BudgetExceeded("forced for the test")
            return real_b4(components, probabilities, y_obs, **kw)

        monkeypatch.setattr(ps, "crps_b4", fake_b4)
    cfg = dataclasses.replace(pl.TINY, rows=(("MIX1", 0.75),), final_records=30,
                              final_marks=((64, 32), (256, 128)))
    return pl.run_chain(cfg)


def _n_online_rows(chain) -> int:
    """Completed FINAL records; every one is online-scored (each run is below the b3 cap of 500)."""
    return sum(1 for b in chain.bundles for r in b["records"] if r.get("completed", True))


@pytest.fixture(scope="module")
def b4_chain():
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv(ps.CRPS_WORKERS_ENV, raising=False)
        mp.delenv(ps.CRPS_CACHE_DIR_ENV, raising=False)
        return _b4_chain(mp)


def test_final_uses_manifest_routine(b4_chain):
    sel, rep = b4_chain.selection_report, b4_chain.report
    vs = rep.validation_scope
    assert vs["crps_implementation_version"] == ps.CRPS_IMPLEMENTATION_VERSION_B4
    w = vs["crps_routine_counts_by_role"]["winner"]
    assert w["family"] == sel.winning_family and w["b4"] > 0
    assert sum(w[k] for k in ROUTINES) == _n_online_rows(b4_chain)
    b0 = vs["crps_routine_counts_by_role"]["b0"]
    assert b0["family"] == "token_linear"
    assert sum(b0[k] for k in ROUTINES) == _n_online_rows(b4_chain)
    assert vs["crps_fallback_flagged"] is False
    assert set(vs["crps_fallback_rows_by_family"]) == {sel.winning_family, "token_linear"}
    assert all(v == 0 for v in vs["crps_fallback_rows_by_family"].values())
    assert rep.strata
    for stratum in rep.strata.values():
        se = stratum["service_evaluation"]
        c = se["online_crps_routine_counts"]
        assert c["winner"]["family"] == sel.winning_family
        assert sum(c["winner"][k] for k in ROUTINES) == se["completed_attempts"] > 0
        if se.get("b0_status") == "FROZEN":
            assert c["b0"]["family"] == "token_linear"
            assert sum(c["b0"][k] for k in ROUTINES) == se["completed_attempts"]


def test_final_fallback_is_flagged(b4_chain, monkeypatch):
    winner = b4_chain.selection_report.winning_family
    assert winner in ("lognormal", "gamma")  # TINY families; the family name is the kernel kind
    chain = _b4_chain(monkeypatch, fail_kind=winner)
    sel, rep = chain.selection_report, chain.report
    assert sel.winning_family == winner
    vs = rep.validation_scope
    assert vs["crps_fallback_flagged"] is True
    assert vs["crps_fallback_rows_by_family"][sel.winning_family] > 0
    w = vs["crps_routine_counts_by_role"]["winner"]
    assert w["b4"] == 0
    assert w[ps.CRPS_ROUTINE_FALLBACK] == vs["crps_fallback_rows_by_family"][sel.winning_family]
    for stratum in rep.strata.values():
        assert stratum["service_evaluation"]["online_crps_routine_counts"]["winner"]["b4"] == 0


def test_final_counts_identical_with_b1(b4_chain, monkeypatch, tmp_path):
    monkeypatch.setenv(ps.CRPS_WORKERS_ENV, "3")
    monkeypatch.setenv(ps.CRPS_CACHE_DIR_ENV, str(tmp_path / "crps"))
    chain = _b4_chain(monkeypatch)
    dump = lambda r: json.dumps(r.strata, sort_keys=True, default=str)
    assert dump(chain.report) == dump(b4_chain.report)
    for key in ("crps_routine_counts_by_role", "crps_fallback_rows_by_family", "crps_fallback_flagged"):
        assert chain.report.validation_scope[key] == b4_chain.report.validation_scope[key]
    assert (tmp_path / "crps" / "crps-results.jsonl").is_file()


def test_legacy_final_report_has_no_routine_keys(monkeypatch):
    chain = _b4_chain(monkeypatch, b4=False)
    vs = chain.report.validation_scope
    assert vs["crps_implementation_version"] == ps.CRPS_IMPLEMENTATION_VERSION
    for key in ("crps_routine_counts_by_role", "crps_fallback_rows_by_family", "crps_fallback_flagged"):
        assert key not in vs
    assert "online_crps_routine_counts" not in json.dumps(chain.report.strata, default=str)


def _fallback_counts(chain) -> dict:
    vs = chain.report.validation_scope
    counts = {k: vs[k] for k in ("crps_fallback_flagged", "crps_fallback_rows_by_family",
                                 "crps_routine_counts_by_role")}
    counts["strata"] = {name: st["service_evaluation"]["online_crps_routine_counts"]
                        for name, st in chain.report.strata.items()}
    return counts


def test_final_fallback_counts_through_the_prefill_path(b4_chain, monkeypatch, tmp_path):
    """Serial, in-process prefill (cache dir set, one worker, so the crps_b4 patch reaches it): the
    forced fallback is counted as in the plain serial run, stored with its routine id, and a resume
    from the same store gives the same counts."""
    winner = b4_chain.selection_report.winning_family
    serial = _fallback_counts(_b4_chain(monkeypatch, fail_kind=winner))
    assert serial["crps_fallback_flagged"] is True
    monkeypatch.setenv(ps.CRPS_WORKERS_ENV, "1")
    monkeypatch.setenv(ps.CRPS_CACHE_DIR_ENV, str(tmp_path))
    chain = _b4_chain(monkeypatch, fail_kind=winner)
    assert chain.selection_report.winning_family == winner
    assert _fallback_counts(chain) == serial
    store = tmp_path / "crps-results.jsonl"
    lines = store.read_text(encoding="utf-8").splitlines()
    assert lines
    assert any('"routine_id": "current_after_b4_fallback"' in ln for ln in lines)
    n_fallback = sum(json.loads(ln)["result"]["routine_id"] == ps.CRPS_ROUTINE_FALLBACK for ln in lines)
    assert n_fallback > 0
    resumed = _b4_chain(monkeypatch, fail_kind=winner)  # second pass reads the same store
    assert _fallback_counts(resumed) == serial
    assert store.read_text(encoding="utf-8").splitlines() == lines  # nothing recomputed
