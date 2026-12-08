"""v4 S5: feature sets under the v2 analysis contract, the hazard side check and the
mean-preservation rule (DR-3 R3.5-R3.7, DR-2 R4.3-R4.4, spec v4 S5). Hand-computed cases."""

from __future__ import annotations

import math
import random

import pytest

import analysis.main.service_model as sm
from analysis.main.length_model import (
    ANALYSIS_CONTRACT_V1,
    ANALYSIS_CONTRACT_V2,
    AnalysisContract,
    FinalSplitLeakageError,
    SplitIsolationError,
    _raw_hazard_features,
    fit_length,
    fit_length_augmented,
    pmf,
    require_v4_contract,
    score_hazard_on_selection,
    v4_contract,
)


def _row(split: str, run: str, *, lin: int, n: int, cap: int, c: int, s: float, **extra: object) -> dict:
    return {
        "split": split, "run_id": run, "request_id": f"{run}-{extra.pop('idx', 0)}",
        "input_tokens": lin, "output_tokens": n, "output_max_tokens": cap, "c_adm": c, "q_adm": 0,
        "service_s": s, "generation_mode": "NATURAL_EOS", **extra,
    }


def _length_rows(split: str, n_rows: int, seed: int, *, c_effect: float = 0.0) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for idx in range(n_rows):
        lin = rng.choice((50, 200, 800))
        c_adm = rng.choice((1, 4, 16))
        hazard = min(0.9, 0.05 + 0.02 * math.log1p(lin) / 7.0 + c_effect * math.log(c_adm))
        n = 1
        while n < 40 and rng.random() >= hazard:
            n += 1
        rows.append(_row(split, f"r{idx % 3}", lin=lin, n=n, cap=40, c=c_adm, s=1.0, idx=idx))
    return rows


def test_default_contract_is_still_v1_and_v4_contract_has_no_task_classes() -> None:
    assert AnalysisContract().schema_version == ANALYSIS_CONTRACT_V1
    cfg = v4_contract()
    assert cfg.schema_version == ANALYSIS_CONTRACT_V2
    assert cfg.task_classes == ()
    with pytest.raises(ValueError, match="no task-class features"):
        fit_length(_length_rows("TRAIN", 20, 1), AnalysisContract(schema_version=ANALYSIS_CONTRACT_V2))


def test_hazard_features_by_hand() -> None:
    assert _raw_hazard_features(3, 100, 9, "anything", (), v4=True) == [math.log(4.0), math.log(101.0)]
    legacy = _raw_hazard_features(3, 100, 9, "A", ("A", "B"))
    assert legacy == [math.log(4.0), math.log(101.0), math.log(9.0), 1.0, 0.0]


def test_v4_length_model_matches_policy_and_ignores_admission_state() -> None:
    cfg = v4_contract()
    model = fit_length(_length_rows("TRAIN", 300, 2), cfg)
    policy = sm.build_default_feature_policy(cfg, cfg)
    assert policy["length_weight_order"] == ["intercept", "log1p_step_n", "log1p_input_tokens"]
    assert len(model.weights) == len(policy["length_weight_order"])
    assert len(model.feature_means) == len(policy["ordered_length_features"])
    x = {"input_tokens": 200}
    p_empty = pmf(model, x, {}, 40)
    assert math.isclose(math.fsum(p_empty), 1.0, abs_tol=1e-12)
    assert p_empty[0] == 0.0
    assert pmf(model, x, {"c_adm": 1}, 40) == p_empty == pmf(model, x, {"c_adm": 16}, 40)
    payload = sm._length_model_to_payload(model)
    assert sm._length_model_from_payload(payload) == model


def test_service_feature_vectors_by_hand() -> None:
    base = sm._feature_vector(100, 20, 4, 3, "", (), uses_q_adm=False)
    assert base == [1.0, math.log(101.0), math.log(21.0), math.log(4.0)]
    clamp_7b = sm.RHO_NOM_CLAMP_BY_MODEL["main7b"]
    rho = sm._feature_vector(100, 20, 4, 3, "", (), uses_q_adm=False, log_rho=sm.log_rho_nom(0.6, clamp_7b))
    assert rho == [*base, math.log(0.6)]
    rho_q = sm._feature_vector(100, 20, 4, 3, "", (), uses_q_adm=True, log_rho=sm.log_rho_nom(0.6, clamp_7b))
    assert rho_q == [*base, math.log(0.6), math.log(4.0)]
    assert sm.family_parts("weibull_rho_q") == ("weibull", True, True)
    assert sm.family_parts("gamma_q") == ("gamma", False, True)
    assert sm.family_parts("lognormal") == ("lognormal", False, False)
    for fam in ("lognormal", "gamma", "weibull"):
        assert sm._COMPLEXITY_RANK[f"{fam}_rho"] > sm._COMPLEXITY_RANK[fam]
        assert sm._COMPLEXITY_RANK[f"{fam}_rho_q"] > sm._COMPLEXITY_RANK[f"{fam}_rho"]


def test_rho_nom_is_clamped_to_the_train_range() -> None:
    # Per-model clamp: record 1 §5b, reviewer ruling 2026-12-08 Q13 (was one global (0.40, 0.92),
    # under which 0.20 was read as 0.40).
    assert sm.RHO_NOM_CLAMP_BY_MODEL == {"main7b": (0.20, 0.92), "external3b": (0.20, 0.85)}
    clamp_7b = sm.RHO_NOM_CLAMP_BY_MODEL["main7b"]
    clamp_3b = sm.RHO_NOM_CLAMP_BY_MODEL["external3b"]
    assert sm.log_rho_nom(0.20, clamp_7b) == math.log(0.20)
    assert sm.log_rho_nom(0.10, clamp_7b) == math.log(0.20)
    assert sm.log_rho_nom(0.99, clamp_7b) == math.log(0.92)
    assert sm.log_rho_nom(0.75, clamp_7b) == math.log(0.75)
    assert sm.log_rho_nom(0.92, clamp_3b) == math.log(0.85)
    assert sm.log_rho_nom(0.20, clamp_3b) == math.log(0.20)
    for bad in (None, "0.6", True, 0.0, -1.0, math.nan):
        with pytest.raises(ValueError, match="rho_target"):
            sm.log_rho_nom(bad, clamp_7b)
    with pytest.raises(ValueError, match="clamp interval"):
        sm.log_rho_nom(0.6, None)


def _service_rows(split: str, runs: int, per_run: int, seed: int, *, sigma: float = 0.3,
                  rho_effect: float = 0.0, with_rho: bool = True, model_id: str | None = None,
                  loads: tuple[float, ...] = (0.40, 0.60, 0.75, 0.92)) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for r in range(runs):
        rho = loads[r % len(loads)]
        for idx in range(per_run):
            lin = rng.choice((50, 200, 800))
            n = rng.randint(5, 60)
            c_adm = rng.choice((1, 4, 16))
            eta = -3.0 + 0.1 * math.log1p(lin) + 0.9 * math.log1p(n) + 0.3 * math.log(c_adm)
            eta += rho_effect * math.log(rho)
            extra = {"rho_target": rho} if with_rho else {}
            if model_id is not None:
                extra["model_id"] = model_id
            rows.append(_row(split, f"{split}-r{r}", lin=lin, n=n, cap=64, c=c_adm,
                             s=math.exp(eta + sigma * rng.gauss(0.0, 1.0)), idx=idx, **extra))
    return rows


def test_v4_service_weights_match_policy_and_round_trip() -> None:
    cfg = v4_contract()
    train = _service_rows("TRAIN", 4, 150, 3, rho_effect=0.5, model_id="main7b")
    policy = sm.build_default_feature_policy(cfg, cfg)
    n_base = len(policy["ordered_service_base_features"])
    assert policy["ordered_service_base_features"] == [
        "intercept", "log1p_input_tokens", "log1p_output_tokens", "log_c_adm"
    ]
    assert policy["task_classes"] == []
    for family, extra in (("lognormal", 0), ("lognormal_rho", 1), ("lognormal_rho_q", 2), ("gamma_q", 1)):
        model = sm.fit_service(train, family, cfg)
        assert len(model.weights_natural) == len(model.weights_fixed) == n_base + extra
        assert model.task_classes == ()
        payload = sm._service_model_to_payload(model)
        assert sm._service_model_from_payload(payload) == model
    rho_model = sm.fit_service(train, "lognormal_rho", cfg)
    assert rho_model.weights_natural[4] == pytest.approx(0.5, abs=0.15)


def test_rho_candidates_are_refused_without_rho_target_or_under_a_v1_contract() -> None:
    cfg = v4_contract()
    no_rho = _service_rows("TRAIN", 4, 30, 4, with_rho=False, model_id="main7b")
    with pytest.raises(ValueError, match="rho_target"):
        sm.fit_service(no_rho, "lognormal_rho", cfg)
    with pytest.raises(ValueError, match="paper1-analysis-contract-v2"):
        sm.fit_service(_service_rows("TRAIN", 4, 30, 4, model_id="main7b"), "lognormal_rho", AnalysisContract())
    model = sm.fit_service(_service_rows("TRAIN", 4, 30, 4, model_id="main7b"), "lognormal_rho", cfg)
    with pytest.raises(ValueError, match="rho_target"):
        sm.service_distribution_spec(model, {"input_tokens": 100}, {"c_adm": 1}, 10)
    spec_low = sm.service_distribution_spec(model, {"input_tokens": 100, "rho_target": 0.20}, {"c_adm": 1}, 10)
    spec_min = sm.service_distribution_spec(model, {"input_tokens": 100, "rho_target": 0.40}, {"c_adm": 1}, 10)
    # 7B: 0.20 lies inside the TRAIN range [0.20, 0.92] and is no longer read as 0.40
    # (record 1 §5b, reviewer ruling 2026-12-08 Q13).
    assert spec_low != spec_min


def test_v3_models_are_refused_for_v4_use_and_forbidden_features_stay_forbidden() -> None:
    legacy_rows = [{**r, "task_class": "SYNTHETIC_RETRIEVAL"} for r in _length_rows("TRAIN", 60, 5)]
    legacy = fit_length(legacy_rows)
    with pytest.raises(ValueError, match="Models frozen under the v3 feature sets"):
        require_v4_contract(legacy.contract, caller="v4 loader")
    require_v4_contract(v4_contract(), caller="v4 loader")
    train = _service_rows("TRAIN", 4, 30, 6, model_id="main7b")
    for name in ("wait_s", "total_s", "future_c", "future_q"):
        with pytest.raises(sm.FutureFeatureLeakageError):
            sm.fit_service(train, "lognormal_rho", v4_contract(), extra_features=(name,))
    assert sm._FORBIDDEN_FEATURES == frozenset(
        {"wait_s", "w", "total_s", "t", "future_c", "future_q", "heldout_label"}
    )


def test_hazard_side_check_split_guards_and_signal() -> None:
    train_null = _length_rows("TRAIN", 600, 7)
    sel_null = _length_rows("SELECTION", 300, 8)
    with pytest.raises(SplitIsolationError):
        fit_length_augmented(sel_null)
    with pytest.raises(FinalSplitLeakageError):
        fit_length_augmented([{**r, "split": "FINAL"} for r in train_null])
    base = fit_length(train_null, v4_contract())
    aug = fit_length_augmented(train_null)
    with pytest.raises(SplitIsolationError):
        score_hazard_on_selection(base, aug, train_null)
    # a single cap M on TRAIN is unidentified: no interval, not a spurious zero-width one
    assert aug.wald_ci95["log1p_output_max_tokens"] is None
    assert aug.standard_errors["log1p_output_max_tokens"] is None
    report = score_hazard_on_selection(base, aug, sel_null)
    assert report["used_for_freeze"] is False
    assert sum(report["n_rows_by_run"].values()) == 300
    assert math.isclose(
        report["mean_log_score_diff"],
        math.fsum(report["mean_log_score_diff_by_run"].values()) / 3, rel_tol=1e-12,
    )

    train_dep = _length_rows("TRAIN", 600, 9, c_effect=0.05)
    sel_dep = _length_rows("SELECTION", 300, 10, c_effect=0.05)
    aug_dep = fit_length_augmented(train_dep)
    low, high = aug_dep.wald_ci95["log_c_adm"]
    assert low > 0.0 and high > low
    dep = score_hazard_on_selection(fit_length(train_dep, v4_contract()), aug_dep, sel_dep)
    assert dep["mean_log_score_diff"] > 0.0
    assert dep["mean_log_score_diff"] > report["mean_log_score_diff"]


def _constant_kernel(median_s: float, sigma: float) -> sm.ServiceModel:
    w = (math.log(median_s), 0.0, 0.0, 0.0)
    return sm.ServiceModel(family="lognormal", weights_fixed=w, weights_natural=w, dispersion=sigma,
                           empirical_samples=(), uses_q_adm=False, task_classes=(), contract=v4_contract())


def _obs_rows(split: str, values_by_run: dict[str, list[float]]) -> list[dict]:
    return [
        _row(split, run, lin=100, n=10, cap=64, c=1, s=s, idx=i)
        for run, values in values_by_run.items() for i, s in enumerate(values)
    ]


def test_mean_preservation_check_by_hand() -> None:
    model = _constant_kernel(1.0, 0.2)
    mean = math.exp(0.02)  # lognormal mean with median 1 and sigma 0.2
    sel = _obs_rows("SELECTION", {"a": [mean, mean], "b": [1.01 * mean] * 2, "c": [0.99 * mean] * 2})
    res = sm.mean_preservation_check(model, sel)
    assert res["ratio_by_run"]["a"] == pytest.approx(1.0, rel=1e-12)
    assert res["ratio_by_run"]["b"] == pytest.approx(1 / 1.01, rel=1e-12)
    ratios = list(res["ratio_by_run"].values())
    centre = math.fsum(ratios) / 3
    sd = math.sqrt(math.fsum((v - centre) ** 2 for v in ratios) / 2)
    half = 4.302652729749462 * sd / math.sqrt(3)
    assert res["ratio"] == pytest.approx(centre, rel=1e-12)
    assert res["ci95"] == pytest.approx([centre - half, centre + half], rel=1e-9)
    assert res["eligible"] is True and res["n_runs"] == 3

    biased = _obs_rows("SELECTION", {r: [0.9 * mean * f] * 2 for r, f in (("a", 1.0), ("b", 1.001), ("c", 0.999))})
    assert sm.mean_preservation_check(model, biased)["eligible"] is False
    two_runs = _obs_rows("SELECTION", {"a": [mean], "b": [mean * 1.001]})
    res2 = sm.mean_preservation_check(model, two_runs)
    assert res2["ci95"] is None and res2["eligible"] is False
    with pytest.raises(SplitIsolationError):
        sm.mean_preservation_check(model, _obs_rows("TRAIN", {"a": [1.0]}))


def test_duan_scale_by_hand_and_train_only() -> None:
    model = _constant_kernel(1.0, 0.2)
    mean = math.exp(0.02)
    train = _obs_rows("TRAIN", {"a": [1.0, 2.0, 3.0]})
    scale = sm.duan_mean_scale(model, train)
    assert scale == pytest.approx(2.0 / mean, rel=1e-12)
    corrected = sm.apply_mean_scale(model, scale)
    assert sm._oracle_mean_s(corrected, train[0]) == pytest.approx(2.0, rel=1e-12)
    assert corrected.dispersion == model.dispersion
    with pytest.raises(SplitIsolationError):
        sm.duan_mean_scale(model, _obs_rows("SELECTION", {"a": [1.0]}))
    with pytest.raises(FinalSplitLeakageError):
        sm.duan_mean_scale(model, _obs_rows("FINAL", {"a": [1.0]}))


def test_select_service_family_v4_three_outcomes() -> None:
    cfg = v4_contract()
    # Sizes chosen so that sampling error of the mean (about 0.4 % here) is small against the
    # 3 % band; with 4 000 TRAIN rows and sigma = 0.5 a correct lognormal kernel misses the band
    # by sampling error alone (ratio 0.977), which is the amplification the rule guards against.
    train = _service_rows("TRAIN", 4, 8000, 11, sigma=0.4)
    sel = _service_rows("SELECTION", 6, 4000, 12, sigma=0.4)

    report, record = sm.select_service_family_v4(train, sel, families=("lognormal", "token_linear"), contract=cfg)
    assert record["status"] == sm.MEAN_ELIGIBLE
    assert record["eligible_families"] == ["lognormal"]  # token_linear fixes sigma = 0.15: biased low
    assert record["checks"]["token_linear"]["eligible"] is False
    assert record["checks"]["token_linear"]["ratio"] < 0.97
    assert report is not None and report.winning_family == "lognormal"
    assert report.candidate_order == ("lognormal",)

    report, record = sm.select_service_family_v4(train, sel, families=("token_linear",), contract=cfg)
    assert record["status"] == sm.MEAN_ELIGIBLE_AFTER_SMEARING
    assert record["correction_estimated_on"] == "TRAIN"
    assert record["mean_scale"] == pytest.approx(math.exp(0.5 * (0.4**2 - 0.15**2)), rel=0.05)
    assert record["checks_after_smearing"]["token_linear"]["eligible"] is True
    assert report is not None
    assert report.winning_model.weights_natural[0] != sm.fit_service(train, "token_linear", cfg).weights_natural[0]

    drifting = [
        {**r, "service_s": r["service_s"] * (0.8, 0.9, 1.0, 1.0, 1.1, 1.2)[int(str(r["run_id"])[-1])]}
        for r in sel
    ]
    report, record = sm.select_service_family_v4(train, drifting, families=("lognormal", "token_linear"), contract=cfg)
    assert report is None
    assert record["status"] == sm.MEAN_NOT_QUALIFIED and record["winning_family"] is None

    with pytest.raises(ValueError, match="v4 feature sets"):
        sm.select_service_family_v4(train, sel, families=("lognormal",), contract=AnalysisContract())


def test_select_v4_empty_train_raises() -> None:
    """Category A, reviewer ruling 2026-12-07 C.2 (audit §4 A2): an empty TRAIN row set is refused
    before the candidate loop instead of ending as a silent NOT_QUALIFIED (audit C1.2a)."""
    sel = _service_rows("SELECTION", 3, 50, 12)
    with pytest.raises(ValueError, match="TRAIN rows must not be empty"):
        sm.select_service_family_v4([], sel, families=("lognormal", "token_linear"), contract=v4_contract())


def test_mean_preservation_check_reports_ratio_by_load() -> None:
    """Category A, reviewer ruling 2026-12-07 C.5 (audit §4): the per-run ratios grouped by the rows'
    rho_target, with run ids. Eligibility, the interval and every other key stay as before."""
    model = _constant_kernel(1.0, 0.2)
    mean = math.exp(0.02)
    loads = {"a": 0.40, "b": 0.40, "c": 0.75, "d": 0.92, "e": None}
    sel = [
        {**r, **({} if loads[r["run_id"]] is None else {"rho_target": loads[r["run_id"]]})}
        for r in _obs_rows("SELECTION", {"a": [mean] * 2, "b": [1.01 * mean] * 2, "c": [0.99 * mean] * 2,
                                         "d": [mean] * 2, "e": [mean] * 2})
    ]
    res = sm.mean_preservation_check(model, sel)
    plain = sm.mean_preservation_check(model, [{k: v for k, v in r.items() if k != "rho_target"} for r in sel])
    assert {k: v for k, v in res.items() if k != "ratio_by_load"} == {
        k: v for k, v in plain.items() if k != "ratio_by_load"}
    assert res["ratio_by_load"] == {
        "0.40": {"a": res["ratio_by_run"]["a"], "b": res["ratio_by_run"]["b"]},
        "0.75": {"c": res["ratio_by_run"]["c"]},
        "0.92": {"d": res["ratio_by_run"]["d"]},
        "NONE": {"e": res["ratio_by_run"]["e"]},
    }
    assert plain["ratio_by_load"] == {"NONE": plain["ratio_by_run"]}


# --- Per-model ln rho_nom clamp (record 1 §5b, reviewer ruling 2026-12-08 Q13, option A) ---------

_LOADS_7B = (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)
_LOADS_3B = (0.20, 0.40, 0.75, 0.85)
_LEGACY_SERVICE_KEYS = {"family", "weights_fixed", "weights_natural", "dispersion", "empirical_samples",
                        "uses_q_adm", "task_classes", "contract"}


def test_rho_clamp_interval_is_stored_per_model_at_fit() -> None:
    cfg = v4_contract()
    m7 = sm.fit_service(_service_rows("TRAIN", 6, 30, 31, model_id="main7b", loads=_LOADS_7B), "lognormal_rho", cfg)
    m3 = sm.fit_service(_service_rows("TRAIN", 4, 30, 32, model_id="external3b", loads=_LOADS_3B), "gamma_rho", cfg)
    assert m7.rho_nom_clamp == (0.20, 0.92)
    assert m3.rho_nom_clamp == (0.20, 0.85)
    payload = sm._service_model_to_payload(m3)
    assert set(payload) == _LEGACY_SERVICE_KEYS | {"rho_nom_clamp"}
    assert payload["rho_nom_clamp"] == [0.20, 0.85]
    assert sm._service_model_from_payload(payload) == m3
    # rho_q kernels carry it too, and the Duan rescale keeps it
    m7q = sm.fit_service(_service_rows("TRAIN", 6, 30, 33, model_id="main7b", loads=_LOADS_7B), "lognormal_rho_q", cfg)
    assert m7q.rho_nom_clamp == (0.20, 0.92)
    assert sm.apply_mean_scale(m7q, 1.1).rho_nom_clamp == (0.20, 0.92)


def test_rho_fit_refuses_missing_mixed_or_unknown_model_id() -> None:
    cfg = v4_contract()
    with pytest.raises(ValueError, match="model_id"):
        sm.fit_service(_service_rows("TRAIN", 4, 20, 34), "lognormal_rho", cfg)
    with pytest.raises(ValueError, match="model_id"):
        sm.fit_service(_service_rows("TRAIN", 4, 20, 34, model_id="main13b"), "lognormal_rho", cfg)
    mixed = (_service_rows("TRAIN", 2, 20, 35, model_id="main7b")
             + _service_rows("TRAIN", 2, 20, 36, model_id="external3b"))
    with pytest.raises(ValueError, match="model_id"):
        sm.fit_service(mixed, "lognormal_rho", cfg)


def test_3b_rho_kernel_clamps_at_0_85_and_7b_does_not() -> None:
    cfg = v4_contract()
    m3 = sm.fit_service(_service_rows("TRAIN", 4, 40, 37, model_id="external3b", loads=_LOADS_3B,
                                      rho_effect=0.5), "lognormal_rho", cfg)
    m7 = sm.fit_service(_service_rows("TRAIN", 6, 40, 38, model_id="main7b", loads=_LOADS_7B,
                                      rho_effect=0.5), "lognormal_rho", cfg)

    def spec(model: sm.ServiceModel, rho: float) -> object:
        return sm.service_distribution_spec(model, {"input_tokens": 100, "rho_target": rho}, {"c_adm": 1}, 10)

    assert spec(m3, 0.92) == spec(m3, 0.85)
    assert spec(m3, 0.85) != spec(m3, 0.75)
    assert spec(m7, 0.92) != spec(m7, 0.85)
    assert spec(m7, 0.20) != spec(m7, 0.40)
    assert spec(m7, 0.10) == spec(m7, 0.20)


def test_load_refuses_rho_model_without_signed_clamp_interval() -> None:
    cfg = v4_contract()
    model = sm.fit_service(_service_rows("TRAIN", 6, 20, 39, model_id="main7b", loads=_LOADS_7B), "lognormal_rho", cfg)
    payload = sm._service_model_to_payload(model)
    missing = {k: v for k, v in payload.items() if k != "rho_nom_clamp"}
    with pytest.raises(sm.ManifestIntegrityError, match="rho_nom_clamp"):
        sm._service_model_from_payload(missing)
    for bad in (None, [0.40, 0.92], [0.20], "0.20,0.92"):
        with pytest.raises(sm.ManifestIntegrityError, match="rho_nom_clamp"):
            sm._service_model_from_payload({**payload, "rho_nom_clamp": bad})
    from dataclasses import replace
    with pytest.raises(sm.ManifestIntegrityError, match="rho_nom_clamp"):
        sm._service_model_to_payload(replace(model, rho_nom_clamp=None))


def test_predict_refuses_rho_model_without_clamp_interval() -> None:
    from dataclasses import replace
    cfg = v4_contract()
    model = sm.fit_service(_service_rows("TRAIN", 6, 20, 40, model_id="main7b", loads=_LOADS_7B), "lognormal_rho", cfg)
    bare = replace(model, rho_nom_clamp=None)
    with pytest.raises(ValueError, match="clamp interval"):
        sm.service_distribution_spec(bare, {"input_tokens": 100, "rho_target": 0.6}, {"c_adm": 1}, 10)


def test_non_rho_kernel_payload_is_unchanged() -> None:
    cfg = v4_contract()
    model = sm.fit_service(_service_rows("TRAIN", 4, 20, 41, model_id="main7b"), "lognormal", cfg)
    assert model.rho_nom_clamp is None
    payload = sm._service_model_to_payload(model)
    assert set(payload) == _LEGACY_SERVICE_KEYS
    with pytest.raises(sm.ManifestIntegrityError, match="rho_nom_clamp"):
        sm._service_model_from_payload({**payload, "rho_nom_clamp": [0.20, 0.92]})
    from dataclasses import replace
    with pytest.raises(sm.ManifestIntegrityError, match="rho_nom_clamp"):
        sm._service_model_to_payload(replace(model, rho_nom_clamp=(0.20, 0.92)))
    # v1 contract feature policy has no clamp key; v4 holds the per-model mapping
    assert "rho_nom_clamp" not in sm.build_default_feature_policy(AnalysisContract(), AnalysisContract())
    assert sm.build_default_feature_policy(cfg, cfg)["rho_nom_clamp"] == {
        "external3b": [0.20, 0.85], "main7b": [0.20, 0.92]}


def _rho_freeze_inputs(model_id: str, loads: tuple[float, ...]):
    from tests.analysis.t8_fixtures import make_t8_freeze_context

    cfg = v4_contract()
    train = _service_rows("TRAIN", len(loads), 40, 42, model_id=model_id, loads=loads, sigma=0.05)
    sel = _service_rows("SELECTION", 4, 8, 43, model_id=model_id, loads=loads, sigma=0.05)
    lm = fit_length(train, cfg)
    report = sm.select_service_family(train, sel, families=("lognormal_rho",), contract=cfg, length_model=lm)
    ctx = make_t8_freeze_context(train, sel, service_contract=cfg, length_contract=cfg)
    return train, lm, report, ctx


def test_freeze_checks_clamp_against_train_rho_range() -> None:
    train, lm, report, ctx = _rho_freeze_inputs("main7b", _LOADS_7B)
    models = {"length": lm, "service": report.winning_model}
    manifest = sm.freeze_models(models, report, freeze_context=ctx, train_rho_rows=train)
    assert manifest.service_model.rho_nom_clamp == (0.20, 0.92)
    # no train_rho rows for a *_rho kernel: refused
    with pytest.raises(sm.ManifestIntegrityError, match="train_rho"):
        sm.freeze_models(models, report, freeze_context=ctx)
    # TRAIN rho range [0.40, 0.92] differs from the stored [0.20, 0.92]: refused
    narrow = [r for r in train if r["rho_target"] != 0.20]
    with pytest.raises(sm.ManifestIntegrityError, match="train_rho"):
        sm.freeze_models(models, report, freeze_context=ctx, train_rho_rows=narrow)
    # rows of another model: refused
    other = [{**r, "model_id": "external3b"} for r in train]
    with pytest.raises(sm.ManifestIntegrityError, match="train_rho"):
        sm.freeze_models(models, report, freeze_context=ctx, train_rho_rows=other)
    # SELECTION rows are not TRAIN rows
    with pytest.raises(SplitIsolationError):
        sm.freeze_models(models, report, freeze_context=ctx,
                         train_rho_rows=[{**r, "split": "SELECTION"} for r in train])


def test_freeze_3b_clamp_and_non_rho_kernel_takes_no_train_rho_rows() -> None:
    train, lm, report, ctx = _rho_freeze_inputs("external3b", _LOADS_3B)
    manifest = sm.freeze_models({"length": lm, "service": report.winning_model}, report,
                                freeze_context=ctx, train_rho_rows=train)
    assert manifest.service_model.rho_nom_clamp == (0.20, 0.85)
    cfg = v4_contract()
    sel = _service_rows("SELECTION", 4, 8, 44, model_id="external3b", loads=_LOADS_3B, sigma=0.05)
    plain = sm.select_service_family(train, sel, families=("lognormal",), contract=cfg, length_model=lm)
    from tests.analysis.t8_fixtures import make_t8_freeze_context
    ctx_plain = make_t8_freeze_context(train, sel, service_contract=cfg, length_contract=cfg)
    sm.freeze_models({"length": lm, "service": plain.winning_model}, plain, freeze_context=ctx_plain)
    with pytest.raises(sm.ManifestIntegrityError, match="train_rho"):
        sm.freeze_models({"length": lm, "service": plain.winning_model}, plain,
                         freeze_context=ctx_plain, train_rho_rows=train)


# ---------------------------------------------------------------- Plan D Task 2 (batch plan A2)
# DR-2 R4.4 point 1 (signed 2026-11-14): *_rho candidates are fitted on OPEN-DEV TRAIN rows only;
# record 2 of 2026-12-07 §2.2 (six kernels) and §3.2 (train_rho = the model's OPEN-DEV TRAIN rows,
# 0.20 included; non-rho kernels use CL-MIX1 + OPEN-DEV TRAIN); reviewer ruling 2026-12-05 B point 7
# (every kernel listed with a status; no silent drop); reviewer ruling 2026-12-08.

SIX = ("lognormal", "lognormal_rho", "gamma", "gamma_rho", "weibull", "weibull_rho")


def _rho_selection_data():
    closed = [{**r, "run_id": f"CL-{r['run_id']}", "request_id": f"CL-{r['request_id']}", "stage": "CL-MIX1",
               "rho_target": None}
              for r in _service_rows("TRAIN", 2, 150, 31, sigma=0.03, with_rho=False, model_id="main7b")]
    open_dev = [{**r, "stage": "OPEN-DEV"} for r in _service_rows(
        "TRAIN", 4, 150, 32, sigma=0.03, rho_effect=0.3, model_id="main7b", loads=(0.20, 0.40, 0.75, 0.92))]
    sel = [{**r, "stage": "OPEN-DEV"} for r in _service_rows(
        "SELECTION", 4, 25, 33, sigma=0.03, rho_effect=0.3, model_id="main7b", loads=(0.40, 0.75, 0.92))]
    return closed + open_dev, open_dev, sel


def _spy_fits(monkeypatch):
    seen: list[tuple[str, frozenset]] = []
    real = sm.fit_service

    def spy(train, family, *a, **k):
        seen.append((family, frozenset(r["request_id"] for r in train)))
        return real(train, family, *a, **k)

    monkeypatch.setattr(sm, "fit_service", spy)
    return seen


def test_rho_candidates_fitted_on_open_dev_train_only(monkeypatch) -> None:
    train_kernel, train_rho, sel = _rho_selection_data()
    seen = _spy_fits(monkeypatch)
    report, rec = sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=train_rho,
                                              contract=v4_contract())
    assert rec["candidate_failures"] == {}
    assert set(rec["checks"]) == set(SIX)  # all six fitted and checked; none dropped
    rho_ids = frozenset(r["request_id"] for r in train_rho)
    kernel_ids = frozenset(r["request_id"] for r in train_kernel)
    assert {fam for fam, _ in seen} == set(SIX)
    for fam, ids in seen:
        assert ids == (rho_ids if fam.endswith("_rho") else kernel_ids), fam
    assert set(rec["kernel_status"]) == set(SIX)
    assert report is not None and rec["winning_family"] == report.winning_family


def test_rho_candidates_without_train_rho_refused() -> None:
    train_kernel, _train_rho, sel = _rho_selection_data()
    with pytest.raises(ValueError, match=r"train_rho \(DR-2 R4.4 point 1\)"):
        sm.select_service_family_v4(train_kernel, sel, families=SIX, contract=v4_contract())
    # a set without *_rho candidates needs no train_rho
    sm.select_service_family_v4(train_kernel, sel, families=("lognormal",), contract=v4_contract())


def test_select_v4_empty_train_rho_raises() -> None:
    """Plan D Task 2 addition (reviewer ruling 2026-12-07 C.2, audit §4 A2): an empty train_rho with a
    *_rho family is refused before the candidate loop (no silent NOT_QUALIFIED)."""
    train_kernel, _train_rho, sel = _rho_selection_data()
    with pytest.raises(ValueError, match="train_rho rows must not be empty"):
        sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=[], contract=v4_contract())
    with pytest.raises(SplitIsolationError):
        sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=sel, contract=v4_contract())


def test_rho_selection_stops_on_missing_or_mixed_model_id() -> None:
    """Reviewer ruling 2026-12-08 (second) Q20: a missing or mixed model_id in the TRAIN rows of a
    *_rho candidate is a data error. Selection stops; it is not a candidate_failures entry."""
    train_kernel, train_rho, sel = _rho_selection_data()
    missing = [{k: v for k, v in r.items() if k != "model_id"} if i == 0 else r
               for i, r in enumerate(train_rho)]
    with pytest.raises(ValueError, match=r"select_service_family_v4: .*model_id.*Q20"):
        sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=missing,
                                    contract=v4_contract())
    mixed = [{**r, "model_id": "external3b"} if i % 2 else r for i, r in enumerate(train_rho)]
    with pytest.raises(ValueError, match=r"select_service_family_v4: .*model_id.*Q20"):
        sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=mixed,
                                    contract=v4_contract())
    # a clean candidate set still selects
    report, rec = sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=train_rho,
                                              contract=v4_contract())
    assert report is not None and rec["candidate_failures"] == {}


def test_rho_selection_stops_on_an_unrecognised_model_id() -> None:
    """Reviewer ruling 2026-12-08 (third) Q29 (F5, extends F1): a single model_id with no signed
    rho_nom clamp interval in the TRAIN rows of a *_rho candidate is a data error. Selection stops; it
    is not a candidate_failures entry."""
    train_kernel, train_rho, sel = _rho_selection_data()
    unknown = [{**r, "model_id": "main13b"} for r in train_rho]
    with pytest.raises(ValueError, match=r"select_service_family_v4: .*'main13b'.*Q29"):
        sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=unknown,
                                    contract=v4_contract())
    not_a_string = [{**r, "model_id": 7} for r in train_rho]
    with pytest.raises(ValueError, match=r"select_service_family_v4: .*Q29"):
        sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=not_a_string,
                                    contract=v4_contract())


def test_duan_scale_of_a_rho_candidate_uses_train_rho(monkeypatch) -> None:
    train_kernel, train_rho, sel = _rho_selection_data()
    real_check, calls = sm.mean_preservation_check, {"n": 0}

    def check(model, selection):  # force the smearing branch: uncorrected checks fail
        calls["n"] += 1
        return {**real_check(model, selection), "eligible": calls["n"] > len(SIX)}

    duan_rows: dict[str, frozenset] = {}
    real_duan = sm.duan_mean_scale

    def duan(model, train):
        duan_rows[model.family] = frozenset(r["request_id"] for r in train)
        return real_duan(model, train)

    monkeypatch.setattr(sm, "mean_preservation_check", check)
    monkeypatch.setattr(sm, "duan_mean_scale", duan)
    report, rec = sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=train_rho,
                                              contract=v4_contract())
    assert rec["status"] == sm.MEAN_ELIGIBLE_AFTER_SMEARING and report is not None
    rho_ids = frozenset(r["request_id"] for r in train_rho)
    kernel_ids = frozenset(r["request_id"] for r in train_kernel)
    assert set(duan_rows) == set(SIX)
    for fam, ids in duan_rows.items():
        assert ids == (rho_ids if fam.endswith("_rho") else kernel_ids), fam
    assert set(rec["kernel_status"].values()) == {"ELIGIBLE_AFTER_SMEARING"}


def test_kernel_status_lists_every_kernel_and_a_fit_failure(monkeypatch) -> None:
    """Reviewer ruling 2026-12-05 B point 7: every candidate carries a status; a candidate whose
    fit fails is listed as FIT_FAILED with its reason, never dropped from the record."""
    train_kernel, train_rho, sel = _rho_selection_data()
    real = sm.fit_service

    def failing(train, family, *a, **k):
        if family == "weibull_rho":
            raise ValueError("synthetic non-convergence")
        return real(train, family, *a, **k)

    monkeypatch.setattr(sm, "fit_service", failing)
    _report, rec = sm.select_service_family_v4(train_kernel, sel, families=SIX, train_rho=train_rho,
                                               contract=v4_contract())
    assert set(rec["kernel_status"]) == set(SIX)
    assert rec["kernel_status"]["weibull_rho"] == "FIT_FAILED"
    assert rec["candidate_failures"] == {"weibull_rho": "synthetic non-convergence"}
    for fam in set(SIX) - {"weibull_rho"}:
        want = "ELIGIBLE" if rec["checks"][fam]["eligible"] else "NOT_MEAN_PRESERVING"
        assert rec["kernel_status"][fam] == want


def test_v3_selection_unchanged_without_train_rho(monkeypatch) -> None:
    """The default train_rho=None leaves select_service_family (v3 callers) as before: every family
    is fitted on ``train``; a train_rho given to it is used only by *_rho families."""
    cfg = v4_contract()
    train_kernel, train_rho, sel = _rho_selection_data()
    fams = ("lognormal", "gamma")
    base = sm.select_service_family(train_kernel, sel, families=fams, contract=cfg)
    same = sm.select_service_family(train_kernel, sel, families=fams, contract=cfg, train_rho=train_rho)
    assert sm._selection_report_to_payload(base) == sm._selection_report_to_payload(same)
    seen = _spy_fits(monkeypatch)
    sm.select_service_family(train_kernel, sel, families=("lognormal_rho",), contract=cfg, train_rho=train_rho)
    assert seen == [("lognormal_rho", frozenset(r["request_id"] for r in train_rho))]
