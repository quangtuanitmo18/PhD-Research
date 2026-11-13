from __future__ import annotations

import copy
import math
from dataclasses import replace

import pytest

from analysis.main.length_model import AnalysisContract, FinalSplitLeakageError, fit_length
from analysis.main.probability_scores import (
    CrpsNumericalError,
    CrpsPolicy,
    UnsupportedTailContractError,
    distribution_cdf,
)
from analysis.main.service_model import (
    FROZEN_MANIFEST_SCHEMA_V1,
    FROZEN_MANIFEST_SCHEMA_V2,
    FutureFeatureLeakageError,
    ManifestIntegrityError,
    build_default_feature_policy,
    crps_from_cdf,
    fit_service,
    freeze_models,
    model_manifest_payload,
    online_cdf,
    online_mixture_components,
    oracle_cdf,
    score_service_observation,
    select_service_family,
    service_distribution_spec,
    verify_model_manifest,
)
from tests.analysis.t8_fixtures import (
    injected_score_failure,
    make_t8_freeze_context,
    make_t8_freeze_fixture,
    make_t8_selection_fixture,
)


def _synthetic_train_and_selection_rows() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    train: list[dict[str, object]] = []
    selection: list[dict[str, object]] = []
    for idx in range(24):
        n_tok = 4 + (idx % 5)
        c_adm = 1 + (idx % 4)
        q_adm = idx % 3
        mode = "FIXED_LENGTH" if idx % 2 == 0 else "NATURAL_EOS"
        task = ("short_qa", "summarization", "continuation")[idx % 3]
        service_s = 0.05 * (64 / 32.0) + 0.04 * n_tok * (1.0 + 0.08 * (c_adm - 1))
        row = {
            "run_id": f"run-train-{idx % 2}",
            "split": "TRAIN",
            "generation_mode": mode,
            "input_tokens": 64,
            "output_max_tokens": 8,
            "output_tokens": 8 if mode == "FIXED_LENGTH" else n_tok,
            "c_adm": c_adm,
            "q_adm": q_adm,
            "task_class": task,
            "service_s": service_s,
        }
        train.append(row)
        selection.append({**row, "run_id": f"run-sel-{idx % 2}", "split": "SELECTION"})
    return train, selection


def test_service_families_fit_and_oracle_vs_online_cdf() -> None:
    train, selection = _synthetic_train_and_selection_rows()
    contract = AnalysisContract()
    length_model = fit_length(train, contract)

    for family in (
        "token_linear",
        "empirical",
        "lognormal",
        "gamma",
        "weibull",
        "lognormal_q",
        "gamma_q",
        "weibull_q",
    ):
        svc = fit_service(train, family, contract)
        x = {"input_tokens": 64, "task_class": "short_qa", "generation_mode": "NATURAL_EOS"}
        z = {"c_adm": 2, "q_adm": 1}
        assert oracle_cdf(svc, 0.0, x, z, 6) == 0.0
        c1 = oracle_cdf(svc, 0.25, x, z, 6)
        c2 = oracle_cdf(svc, 1.50, x, z, 6)
        assert 0.0 <= c1 <= c2 <= 1.0

        spec = service_distribution_spec(svc, x, z, 6)
        assert distribution_cdf(spec, 0.25) == pytest.approx(c1, abs=1e-15)
        assert distribution_cdf(spec, 1.50) == pytest.approx(c2, abs=1e-15)

        # Online CDF never receives actual N; for FIXED_LENGTH it must equal oracle_cdf at N=M
        x_fixed = {"input_tokens": 64, "task_class": "short_qa", "generation_mode": "FIXED_LENGTH"}
        assert online_cdf(svc, length_model, 0.5, x_fixed, z, 8) == pytest.approx(
            oracle_cdf(svc, 0.5, x_fixed, z, 8)
        )

    selection_report = select_service_family(
        train,
        selection,
        families=("token_linear", "lognormal", "gamma", "weibull"),
        contract=contract,
    )
    assert selection_report.winning_family in {"token_linear", "lognormal", "gamma", "weibull"}
    ctx = make_t8_freeze_context(train, selection, service_contract=contract, length_contract=contract)
    manifest = freeze_models(
        {"length": length_model, "service": selection_report.winning_model},
        selection_report,
        freeze_context=ctx,
    )
    assert manifest.frozen is True
    assert manifest.schema_version == FROZEN_MANIFEST_SCHEMA_V2
    assert manifest.winning_family == selection_report.winning_family
    verify_model_manifest(manifest, manifest.manifest_sha256)


def test_crps_retains_forecast_tail() -> None:
    got = crps_from_cdf(
        lambda s: float(s >= 100),
        1,
        upper_s=101,
        support_upper_s=100,
        breakpoints_s=(100,),
        steps=40400,
    )
    assert got == pytest.approx(99, abs=0.01)


def test_crps_quadrature_and_leakage_guards() -> None:
    # Step CDF at y0 = 1.0 -> CRPS(delta_1.0, y_obs=1.5) == |1.5 - 1.0| = 0.5 with explicit support contract
    val = crps_from_cdf(
        lambda s: 0.0 if s < 1.0 else 1.0,
        1.5,
        upper_s=4.0,
        support_upper_s=1.0,
        breakpoints_s=(1.0,),
        steps=2000,
    )
    assert val == pytest.approx(0.5, abs=1e-9)

    # Unannotated observation-only upper_s must fail closed (never return 3.005)
    with pytest.raises(UnsupportedTailContractError):
        crps_from_cdf(lambda s: 0.0 if s < 100.0 else 1.0, 1.0)

    train, _ = _synthetic_train_and_selection_rows()
    contract = AnalysisContract()
    with pytest.raises(FinalSplitLeakageError):
        fit_service([{**train[0], "split": "FINAL"}], "lognormal", contract)

    with pytest.raises(FutureFeatureLeakageError):
        fit_service(train, "lognormal", contract, extra_features=("wait_s",))


def test_c6_i4_canonical_task_classes_token_linear_lognormal_unbiased_online_selection_and_full_freeze_hash() -> None:
    # C6.1: Canonical task classes from nvidia_workload ("SYNTHETIC_RETRIEVAL", "BOUNDED_SUMMARIZATION", "TEXT_CONTINUATION")
    contract = AnalysisContract()
    assert "SYNTHETIC_RETRIEVAL" in contract.task_classes
    assert "BOUNDED_SUMMARIZATION" in contract.task_classes
    assert "TEXT_CONTINUATION" in contract.task_classes

    # C6.3: LogNormal median at s = exp(E[log S | X]) must be 0.5 (no double -0.5*sigma^2 shift!)
    constant_rows = [
        {
            "run_id": "r1",
            "split": "TRAIN",
            "generation_mode": "FIXED_LENGTH",
            "input_tokens": 64,
            "output_max_tokens": 8,
            "output_tokens": 8,
            "c_adm": 1,
            "q_adm": 0,
            "task_class": "SYNTHETIC_RETRIEVAL",
            "service_s": 2.0,
        }
        for _ in range(12)
    ]
    ln_model = fit_service(constant_rows, "lognormal", contract)
    x_const = {
        "input_tokens": 64,
        "task_class": "SYNTHETIC_RETRIEVAL",
        "generation_mode": "FIXED_LENGTH",
    }
    z_const = {"c_adm": 1, "q_adm": 0}
    assert oracle_cdf(ln_model, 2.0, x_const, z_const, 8) == pytest.approx(0.5, abs=1e-3)

    # C6.2: token_linear must fit linear token effects on service_s (distinct from lognormal)
    tl_model = fit_service(constant_rows, "token_linear", contract)
    assert tl_model.family == "token_linear"

    # C6.4 & I4: select_service_family uses fixed length_model for online CRPS and freeze_models hashes all fields
    train, selection = _synthetic_train_and_selection_rows()
    length_model = fit_length(train, contract)
    sel_online = select_service_family(
        train,
        selection,
        families=("token_linear", "lognormal", "lognormal_q"),
        contract=contract,
        length_model=length_model,
    )
    ctx = make_t8_freeze_context(train, selection, service_contract=contract, length_contract=contract)
    m1 = freeze_models(
        {"length": length_model, "service": sel_online.winning_model},
        sel_online,
        freeze_context=ctx,
    )
    # D-R1 (signed 2026-11-13): an unconverged length model is refused at freeze, so the
    # all-fields-hashed check mutates the iteration count instead of the converged flag.
    assert length_model.converged is True
    with pytest.raises(ManifestIntegrityError, match="did not converge"):
        freeze_models(
            {"length": replace(length_model, converged=False), "service": sel_online.winning_model},
            sel_online,
            freeze_context=ctx,
        )
    mutated_length = replace(length_model, iterations=length_model.iterations + 1)
    m2 = freeze_models(
        {"length": mutated_length, "service": sel_online.winning_model},
        sel_online,
        freeze_context=ctx,
    )
    assert m1.manifest_sha256 != m2.manifest_sha256
    assert math.isfinite(sel_online.mean_crps_by_family["lognormal_q"])


def test_t8_changed_service_rejected_with_original_external_anchor() -> None:
    manifest, expected = make_t8_freeze_fixture()
    changed = replace(
        manifest.service_model,
        dispersion=manifest.service_model.dispersion + 0.1,
    )
    tampered = replace(manifest, service_model=changed)
    with pytest.raises(ManifestIntegrityError):
        verify_model_manifest(tampered, expected)


def test_t8_manifest_winner_validation_and_field_tamper_matrix() -> None:
    train, selection, length_model = make_t8_selection_fixture()
    contract = AnalysisContract()
    sel_report = select_service_family(
        train,
        selection,
        families=("token_linear", "lognormal", "gamma", "weibull"),
        contract=contract,
        length_model=length_model,
    )
    ctx = make_t8_freeze_context(train, selection, service_contract=contract, length_contract=contract)

    # Missing FreezeContext must fail closed
    with pytest.raises(ManifestIntegrityError, match="FreezeContext"):
        freeze_models({"length": length_model, "service": sel_report.winning_model}, sel_report)

    # Supplied service model with different family than winner is rejected
    other_fam = "weibull" if sel_report.winning_family != "weibull" else "gamma"
    other_model = fit_service(train, other_fam, contract)
    with pytest.raises(ManifestIntegrityError):
        freeze_models({"length": length_model, "service": other_model}, sel_report, freeze_context=ctx)

    # Supplied service model with same family name as winner but altered weights/dispersion is rejected
    same_fam_altered = replace(
        sel_report.winning_model,
        weights_fixed=(
            sel_report.winning_model.weights_fixed[0] + 0.01,
            *sel_report.winning_model.weights_fixed[1:],
        ),
    )
    with pytest.raises(ManifestIntegrityError):
        freeze_models({"length": length_model, "service": same_fam_altered}, sel_report, freeze_context=ctx)

    manifest = freeze_models(
        {"length": length_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx,
    )
    orig_anchor = manifest.manifest_sha256
    verify_model_manifest(manifest, orig_anchor)

    # Even if an attacker mutates both winning_model and service_model AND recomputes manifest_sha256,
    # verification against the original external anchor must reject it!
    tampered_sel = replace(sel_report, winning_model=same_fam_altered)
    recomputed_manifest = freeze_models(
        {"length": length_model, "service": same_fam_altered},
        tampered_sel,
        freeze_context=ctx,
    )
    assert recomputed_manifest.manifest_sha256 != orig_anchor
    with pytest.raises(ManifestIntegrityError):
        verify_model_manifest(recomputed_manifest, orig_anchor)

    # Tamper matrix across every predictive field, contract, policy, and source digest
    assert manifest.freeze_context is not None
    tamper_cases = [
        replace(manifest, schema_version=FROZEN_MANIFEST_SCHEMA_V1),
        replace(manifest, frozen=False),
        replace(manifest, winning_family="empirical"),
        replace(
            manifest,
            service_model=replace(
                manifest.service_model,
                task_classes=tuple(reversed(manifest.service_model.task_classes)),
            ),
        ),
        replace(
            manifest,
            service_model=replace(
                manifest.service_model,
                weights_natural=(
                    manifest.service_model.weights_natural[0] + 0.05,
                    *manifest.service_model.weights_natural[1:],
                ),
            ),
        ),
        replace(
            manifest,
            service_model=replace(
                manifest.service_model,
                empirical_samples=(
                    manifest.service_model.empirical_samples[0] + 0.1,
                    *manifest.service_model.empirical_samples[1:],
                ),
            ),
        ),
        replace(
            manifest,
            service_model=replace(
                manifest.service_model,
                contract=replace(manifest.service_model.contract, l2_penalty=0.5),
            ),
        ),
        replace(
            manifest,
            length_model=replace(
                manifest.length_model,
                feature_means=(
                    manifest.length_model.feature_means[0] + 1.0,
                    *manifest.length_model.feature_means[1:],
                ),
            ),
        ),
        replace(
            manifest,
            length_model=replace(
                manifest.length_model,
                feature_stds=(0.0, *manifest.length_model.feature_stds[1:]),
            ),
        ),
        replace(
            manifest,
            freeze_context=replace(
                manifest.freeze_context,
                crps_policy=CrpsPolicy(abs_tol_s=1e-6),
            ),
        ),
        replace(
            manifest,
            freeze_context=replace(
                manifest.freeze_context,
                evaluation_policy={
                    **dict(manifest.freeze_context.evaluation_policy),
                    "deadlines_s": [0.5, 1.5, 2.0],
                },
            ),
        ),
        replace(
            manifest,
            freeze_context=replace(
                manifest.freeze_context,
                source_file_digests={
                    **dict(manifest.freeze_context.source_file_digests),
                    "analysis/main/probability_scores.py": "a" * 64,
                },
            ),
        ),
        replace(
            manifest,
            freeze_context=replace(
                manifest.freeze_context,
                dependency_lock_sha256="b" * 64,
            ),
        ),
    ]
    for bad_manifest in tamper_cases:
        with pytest.raises(ManifestIntegrityError):
            verify_model_manifest(bad_manifest, orig_anchor)

    # Boolean in numeric field or NaN in weights must be rejected
    bool_weight_model = replace(
        manifest.service_model,
        weights_fixed=(True, *manifest.service_model.weights_fixed[1:]),  # type: ignore[arg-type]
    )
    with pytest.raises(ManifestIntegrityError):
        model_manifest_payload(replace(manifest, service_model=bool_weight_model))

    nan_weight_model = replace(
        manifest.service_model,
        weights_fixed=(math.nan, *manifest.service_model.weights_fixed[1:]),
    )
    with pytest.raises(ManifestIntegrityError):
        model_manifest_payload(replace(manifest, service_model=nan_weight_model))

    # Dict insertion-order invariance & caller mutation isolation
    reversed_prov = dict(reversed(list(ctx.selection_provenance.items())))
    reversed_src = dict(reversed(list(ctx.source_file_digests.items())))
    mutable_eval = copy.deepcopy(dict(ctx.evaluation_policy))
    ctx_reordered = replace(
        ctx,
        selection_provenance=reversed_prov,
        source_file_digests=reversed_src,
        evaluation_policy=mutable_eval,
    )
    m_reordered = freeze_models(
        {"length": length_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx_reordered,
    )
    assert m_reordered.manifest_sha256 == orig_anchor
    # Mutating caller dict after freeze_models must not mutate frozen manifest
    mutable_eval["deadlines_s"].append(99.0)  # type: ignore[union-attr]
    verify_model_manifest(m_reordered, orig_anchor)


def test_t8_online_no_actual_length_leakage_and_equal_run_aggregation() -> None:
    train, selection, length_model = make_t8_selection_fixture()
    contract = AnalysisContract()
    svc = fit_service(train, "lognormal", contract)

    nat_row = {
        "run_id": "run-sel-0",
        "split": "SELECTION",
        "generation_mode": "NATURAL_EOS",
        "input_tokens": 64,
        "output_max_tokens": 8,
        "output_tokens": 2,
        "c_adm": 2,
        "q_adm": 1,
        "task_class": "SYNTHETIC_RETRIEVAL",
        "service_s": 0.35,
    }
    nat_row_diff_n = {**nat_row, "output_tokens": 7}

    # Online CRPS must NOT depend on actual output_tokens N
    online_1 = score_service_observation(svc, nat_row, length_model=length_model)
    online_2 = score_service_observation(svc, nat_row_diff_n, length_model=length_model)
    assert online_1.value_s == pytest.approx(online_2.value_s, abs=1e-15)

    # Oracle CRPS DOES depend on actual output_tokens N
    oracle_1 = score_service_observation(svc, nat_row, length_model=None)
    oracle_2 = score_service_observation(svc, nat_row_diff_n, length_model=None)
    assert oracle_1.value_s != pytest.approx(oracle_2.value_s, abs=1e-6)

    # Changing the length_model weights legitimately changes the online CRPS
    altered_length = replace(
        length_model,
        weights=(length_model.weights[0] + 1.5, *length_model.weights[1:]),
    )
    online_altered = score_service_observation(svc, nat_row, length_model=altered_length)
    assert online_altered.value_s != pytest.approx(online_1.value_s, abs=1e-6)

    # Equal-run aggregation test on unequal run sizes (1 row in run-small vs 9 rows in run-large)
    unequal_selection = [
        {**selection[0], "run_id": "run-small", "service_s": 0.90},
        *[{**selection[1], "run_id": "run-large", "service_s": 0.20} for _ in range(9)],
    ]
    sel_unequal = select_service_family(
        train,
        unequal_selection,
        families=("lognormal", "gamma"),
        contract=contract,
        length_model=length_model,
    )
    for fam in ("lognormal", "gamma"):
        r_small = sel_unequal.per_run_crps_by_family[fam]["run-small"]
        r_large = sel_unequal.per_run_crps_by_family[fam]["run-large"]
        equal_run_mean = 0.5 * (r_small + r_large)
        pooled_mean = (1.0 * r_small + 9.0 * r_large) / 10.0
        assert sel_unequal.mean_crps_by_family[fam] == pytest.approx(equal_run_mean, abs=1e-14)
        assert sel_unequal.mean_crps_by_family[fam] != pytest.approx(pooled_mean, abs=1e-3)


def test_t8_numeric_failure_cannot_silently_drop_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    train, selection, length = make_t8_selection_fixture()
    with injected_score_failure(monkeypatch, family="gamma"), pytest.raises(CrpsNumericalError):
        select_service_family(
            train,
            selection,
            families=("lognormal", "gamma"),
            length_model=length,
        )


def test_t8_round2_feature_policy_zero_iterations_negative_zero_and_strict_int_guards() -> None:
    contract = AnalysisContract()
    fp = build_default_feature_policy(contract, contract)
    expected_task_feats = [f"task_{tc}" for tc in contract.task_classes]
    assert fp["ordered_length_features"] == [
        "log1p_step_n",
        "log1p_input_tokens",
        "log1p_output_max_tokens",
        "log_c_adm",
        *expected_task_feats,
    ]
    assert fp["length_weight_order"] == [
        "intercept",
        "log1p_step_n",
        "log1p_input_tokens",
        "log1p_output_max_tokens",
        "log_c_adm",
        *expected_task_feats,
    ]
    assert fp["cap_semantics"] == "FIXED_LENGTH_POINT_MASS_AT_M_NATURAL_EOS_CAPPED_HAZARD_PMF_ON_0_TO_M"
    assert fp["task_class_aliases"] == {
        "short_qa": "SYNTHETIC_RETRIEVAL",
        "summarization": "BOUNDED_SUMMARIZATION",
        "continuation": "TEXT_CONTINUATION",
    }

    # P2-2: FIXED_LENGTH-only training rows produce LengthModel(iterations=0, converged=True), which must freeze cleanly
    train, selection, _ = make_t8_selection_fixture()
    fixed_train = [{**r, "generation_mode": "FIXED_LENGTH", "output_tokens": 8} for r in train]
    fixed_selection = [{**r, "generation_mode": "FIXED_LENGTH", "output_tokens": 8} for r in selection]
    fixed_len_model = fit_length(fixed_train, contract)
    assert fixed_len_model.iterations == 0
    assert fixed_len_model.converged is True
    sel_fixed = select_service_family(
        fixed_train,
        fixed_selection,
        families=("token_linear", "lognormal"),
        contract=contract,
        length_model=fixed_len_model,
    )
    ctx_fixed = make_t8_freeze_context(fixed_train, fixed_selection, service_contract=contract, length_contract=contract)
    manifest_fixed = freeze_models(
        {"length": fixed_len_model, "service": sel_fixed.winning_model},
        sel_fixed,
        freeze_context=ctx_fixed,
    )
    verify_model_manifest(manifest_fixed, manifest_fixed.manifest_sha256)

    # P2-3: -0.0 and +0.0 in weights or means must normalize to +0.0 and produce identical manifest_sha256
    pos_zero_len = replace(fixed_len_model, weights=(0.0, *fixed_len_model.weights[1:]))
    neg_zero_len = replace(fixed_len_model, weights=(-0.0, *fixed_len_model.weights[1:]))
    m_pos = freeze_models(
        {"length": pos_zero_len, "service": sel_fixed.winning_model},
        sel_fixed,
        freeze_context=ctx_fixed,
    )
    m_neg = freeze_models(
        {"length": neg_zero_len, "service": sel_fixed.winning_model},
        sel_fixed,
        freeze_context=ctx_fixed,
    )
    assert m_pos.manifest_sha256 == m_neg.manifest_sha256
    assert model_manifest_payload(m_pos) == model_manifest_payload(m_neg)

    # P3-1: Non-integer floats for N or M must be rejected rather than truncated
    x = {"input_tokens": 64, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "NATURAL_EOS"}
    z = {"c_adm": 1, "q_adm": 0}
    with pytest.raises(ValueError, match="non-negative integer"):
        service_distribution_spec(sel_fixed.winning_model, x, z, 3.7)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="positive integer"):
        online_mixture_components(sel_fixed.winning_model, fixed_len_model, x, z, 3.7)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def token_boundary_models():
    train, selection, length = make_t8_selection_fixture()
    service = fit_service(train, "token_linear")
    return train, selection, length, service


@pytest.mark.parametrize("bad", [3.7, 3.0, True, "3", -1])
@pytest.mark.parametrize("entry", ["oracle", "online", "score_oracle", "score_online",
                                   "select_oracle", "select_online", "fit"])
def test_closeout_token_counts_rejected_before_coercion(token_boundary_models, bad, entry):
    train, selection, length, service = token_boundary_models
    row = dict(selection[0])
    x = {"input_tokens": 64, "task_class": row["task_class"],
         "generation_mode": "FIXED_LENGTH"}
    z = {"c_adm": 1, "q_adm": 0}
    field = "output_max_tokens" if entry.endswith("online") else "output_tokens"
    row[field] = bad
    with pytest.raises(ValueError, match="integer"):
        if entry == "oracle":
            oracle_cdf(service, 1.0, x, z, bad)
        elif entry == "online":
            online_cdf(service, length, 1.0, x, z, bad)
        elif entry.startswith("score"):
            score_service_observation(service, row,
                                      length_model=length if entry.endswith("online") else None)
        elif entry.startswith("select"):
            select_service_family(train, [row], families=("token_linear",),
                                  length_model=length if entry.endswith("online") else None)
        else:
            fit_service([{**train[0], "output_tokens": bad}], "token_linear")


@pytest.mark.parametrize("s", [0.0, -1.0])
def test_closeout_cdf_shortcut_still_checks_token_types(token_boundary_models, s):
    _, selection, length, service = token_boundary_models
    x = {"input_tokens": 64, "task_class": selection[0]["task_class"],
         "generation_mode": "FIXED_LENGTH"}
    z = {"c_adm": 1, "q_adm": 0}
    with pytest.raises(ValueError, match="integer"):
        oracle_cdf(service, s, x, z, 3.7)
    with pytest.raises(ValueError, match="integer"):
        online_cdf(service, length, s, x, z, 3.7)
    assert oracle_cdf(service, s, x, z, 0) == 0.0
    assert online_cdf(service, length, s, x, z, 3) == 0.0


def test_closeout_online_requires_cap_not_actual_length(token_boundary_models):
    _, selection, length, service = token_boundary_models
    row = dict(selection[0])
    row.pop("output_max_tokens")
    with pytest.raises(KeyError, match="output_max_tokens"):
        score_service_observation(service, row, length_model=length)
    row["output_max_tokens"] = 8
    row.pop("output_tokens")
    assert math.isfinite(score_service_observation(service, row, length_model=length).value_s)


def test_t9_distribution_moments_match_closed_form_oracles() -> None:
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    # 1. LogNormal(0, 1)
    spec_ln = sm.DistributionSpec(kind="lognormal", parameters=(0.0, 1.0))
    m_ln = sm.distribution_moments(spec_ln)
    assert abs(m_ln.mean_s - fx.LN01_MEAN_S) <= 1e-12
    assert abs(m_ln.second_moment_s2 - fx.LN01_SECOND_MOMENT_S2) <= 1e-12
    assert abs(m_ln.variance_s2 - fx.LN01_VARIANCE_S2) <= 1e-12
    assert abs(m_ln.scv - fx.LN01_SCV) <= 1e-12

    # 2. Gamma(k=2, theta=3)
    spec_gamma = sm.DistributionSpec(kind="gamma", parameters=(2.0, 3.0))
    m_gamma = sm.distribution_moments(spec_gamma)
    assert abs(m_gamma.mean_s - fx.GAMMA_2_3_MEAN_S) <= 1e-12
    assert abs(m_gamma.second_moment_s2 - fx.GAMMA_2_3_SECOND_MOMENT_S2) <= 1e-12
    assert abs(m_gamma.variance_s2 - fx.GAMMA_2_3_VARIANCE_S2) <= 1e-12
    assert abs(m_gamma.scv - fx.GAMMA_2_3_SCV) <= 1e-12

    # 3. Weibull(k=2, lambda=1)
    spec_w2 = sm.DistributionSpec(kind="weibull", parameters=(2.0, 1.0))
    m_w2 = sm.distribution_moments(spec_w2)
    assert abs(m_w2.mean_s - fx.WEIBULL_2_1_MEAN_S) <= 1e-12
    assert abs(m_w2.second_moment_s2 - fx.WEIBULL_2_1_SECOND_MOMENT_S2) <= 1e-12
    assert abs(m_w2.variance_s2 - fx.WEIBULL_2_1_VARIANCE_S2) <= 1e-12
    assert abs(m_w2.scv - fx.WEIBULL_2_1_SCV) <= 1e-12

    # 4. Weibull(k=0.5, lambda=1)
    spec_w05 = sm.DistributionSpec(kind="weibull", parameters=(0.5, 1.0))
    m_w05 = sm.distribution_moments(spec_w05)
    assert abs(m_w05.mean_s - fx.WEIBULL_05_1_MEAN_S) <= 1e-12
    assert abs(m_w05.second_moment_s2 - fx.WEIBULL_05_1_SECOND_MOMENT_S2) <= 1e-12
    assert abs(m_w05.variance_s2 - fx.WEIBULL_05_1_VARIANCE_S2) <= 1e-12
    assert abs(m_w05.scv - fx.WEIBULL_05_1_SCV) <= 1e-12

    # 5. Empirical({1, 2, 6}, (1/3, 1/3, 1/3))
    spec_emp = sm.DistributionSpec(
        kind="empirical",
        support=fx.EMPIRICAL_126_SUPPORT,
        probabilities=fx.EMPIRICAL_126_PROBS,
    )
    m_emp = sm.distribution_moments(spec_emp)
    assert abs(m_emp.mean_s - fx.EMPIRICAL_126_MEAN_S) <= 1e-12
    assert abs(m_emp.second_moment_s2 - fx.EMPIRICAL_126_SECOND_MOMENT_S2) <= 1e-12
    assert abs(m_emp.variance_s2 - fx.EMPIRICAL_126_VARIANCE_S2) <= 1e-12
    assert abs(m_emp.scv - fx.EMPIRICAL_126_SCV) <= 1e-12

    # 6. ServiceModel mean vs median separation across families
    contract = AnalysisContract()
    zero_w = tuple(0.0 for _ in range(4 + len(contract.task_classes)))
    x = {"input_tokens": 256, "task_class": contract.task_classes[0], "generation_mode": "FIXED_LENGTH"}
    z = {"c_adm": 1, "q_adm": 0}
    for fam in ("token_linear", "lognormal", "gamma", "weibull"):
        mdl = sm.ServiceModel(
            family=fam,
            weights_fixed=zero_w,
            weights_natural=zero_w,
            dispersion=0.8,
            empirical_samples=(1.0, 2.0, 6.0),
            uses_q_adm=False,
            task_classes=contract.task_classes,
            contract=contract,
        )
        mom = sm.service_moments(mdl, x, z, 128)
        es, es2 = mom
        assert es == mom.mean_s and es2 == mom.second_moment_s2
        med = sm.service_median(mdl, x, z, 128)
        assert mom.mean_s > med
        # Family-specific parameterisation (decision 2026-11-01, D8) with eta = 0:
        # lognormal exp(eta) = median; gamma exp(eta) = mean (dispersion = CV);
        # Weibull exp(eta) = scale and dispersion = 1/k.
        expected_mean = {
            "token_linear": math.exp(0.5 * 0.15**2),
            "lognormal": math.exp(0.5 * 0.8**2),
            "gamma": 1.0,
            "weibull": math.gamma(1.0 + 0.8),
        }[fam]
        assert abs(mom.mean_s - expected_mean) <= 1e-12


def test_t9_lognormal_mean_is_not_median() -> None:
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    spec_ln = sm.DistributionSpec(kind="lognormal", parameters=(0.0, 1.0))
    es, es2 = sm.distribution_moments(spec_ln)
    median_s = sm.distribution_quantile(spec_ln, 0.5)
    assert abs(median_s - fx.LN01_MEDIAN_S) <= 1e-12
    assert abs(es - fx.LN01_MEAN_S) <= 1e-12
    assert abs(es2 - fx.LN01_SECOND_MOMENT_S2) <= 1e-12
    assert es > median_s
    assert not hasattr(sm, "_predict_mean_service")


def test_t9_online_service_moments_law_of_total_variance(token_boundary_models) -> None:
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    # Exact two-point mixture oracle (1, 3) with weights (1/4, 3/4)
    m_mix = sm.mixture_moments(
        (
            sm.DistributionSpec(kind="point", parameters=(1.0,)),
            sm.DistributionSpec(kind="point", parameters=(3.0,)),
        ),
        (0.25, 0.75),
    )
    assert abs(m_mix.mean_s - fx.MIXTURE_13_MEAN_S) <= 1e-12
    assert abs(m_mix.second_moment_s2 - fx.MIXTURE_13_SECOND_MOMENT_S2) <= 1e-12
    assert abs(m_mix.variance_s2 - fx.MIXTURE_13_VARIANCE_S2) <= 1e-12
    assert abs(m_mix.scv - fx.MIXTURE_13_SCV) <= 1e-12

    # Online mixture on fitted service + length model
    _, selection, length, service = token_boundary_models
    x_fixed = {
        "input_tokens": 64,
        "task_class": selection[0]["task_class"],
        "generation_mode": "FIXED_LENGTH",
    }
    x_nat = {
        "input_tokens": 64,
        "task_class": selection[0]["task_class"],
        "generation_mode": "NATURAL_EOS",
    }
    z = {"c_adm": 1, "q_adm": 0}
    m_fixed_onl = sm.online_service_moments(service, length, x_fixed, z, 16)
    m_fixed_ora = sm.service_moments(service, x_fixed, z, 16)
    assert abs(m_fixed_onl.mean_s - m_fixed_ora.mean_s) <= 1e-15
    assert abs(m_fixed_onl.second_moment_s2 - m_fixed_ora.second_moment_s2) <= 1e-15

    m_nat_onl = sm.online_service_moments(service, length, x_nat, z, 16)
    specs, probs = online_mixture_components(service, length, x_nat, z, 16)
    comp_moms = [sm.distribution_moments(sp) for sp in specs]
    within_var = math.fsum(p * cm.variance_s2 for p, cm in zip(probs, comp_moms, strict=True))
    between_var = math.fsum(
        p * ((cm.mean_s - m_nat_onl.mean_s) ** 2) for p, cm in zip(probs, comp_moms, strict=True)
    )
    assert abs(m_nat_onl.variance_s2 - (within_var + between_var)) <= 1e-12


def test_t9_distribution_quantile_and_service_median() -> None:
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    spec_ln = sm.DistributionSpec(kind="lognormal", parameters=(0.0, 1.0))
    assert abs(sm.distribution_quantile(spec_ln, 0.5) - fx.LN01_MEDIAN_S) <= 1e-12
    assert abs(sm.distribution_quantile(spec_ln, fx.LN01_P_SIGMA1) - fx.LN01_Q_SIGMA1_S) <= 1e-12

    spec_w2 = sm.DistributionSpec(kind="weibull", parameters=(2.0, 1.0))
    assert abs(sm.distribution_quantile(spec_w2, 0.5) - fx.WEIBULL_2_1_MEDIAN_S) <= 1e-12
    assert abs(sm.distribution_cdf(spec_w2, sm.distribution_quantile(spec_w2, 0.75)) - 0.75) <= 1e-12
    # Weibull closed-form vs bisection equality to <= 1e-10 relative error
    for p_check in (0.1, 0.5, 0.9):
        q_closed = sm.distribution_quantile(spec_w2, p_check)
        q_bisect = sm._bisection_distribution_quantile(spec_w2, p_check)
        assert abs(q_closed - q_bisect) / q_closed <= 1e-10

    spec_w05 = sm.DistributionSpec(kind="weibull", parameters=(0.5, 1.0))
    assert abs(sm.distribution_quantile(spec_w05, 0.5) - fx.WEIBULL_05_1_MEDIAN_S) <= 1e-12

    spec_gamma = sm.DistributionSpec(kind="gamma", parameters=(2.0, 3.0))
    for p in (0.1, 0.5, 0.9):
        q = sm.distribution_quantile(spec_gamma, p)
        assert abs(sm.distribution_cdf(spec_gamma, q) - p) <= 1e-10

    # Quantiles > 60 s must not be capped at 60 s
    spec_ln_large = sm.DistributionSpec(kind="lognormal", parameters=(6.0, 0.5))
    q_ln_large = sm.distribution_quantile(spec_ln_large, 0.5)
    assert q_ln_large > 400.0
    assert abs(q_ln_large - math.exp(6.0)) <= 1e-10
    spec_gamma_large = sm.DistributionSpec(kind="gamma", parameters=(2.0, 50.0))
    q_gamma_large = sm.distribution_quantile(spec_gamma_large, 0.5)
    assert q_gamma_large > 80.0
    assert abs(sm.distribution_cdf(spec_gamma_large, q_gamma_large) - 0.5) <= 1e-10

    spec_emp = sm.DistributionSpec(
        kind="empirical",
        support=fx.EMPIRICAL_126_SUPPORT,
        probabilities=fx.EMPIRICAL_126_PROBS,
    )
    assert sm.distribution_quantile(spec_emp, 0.1) == 1.0
    assert sm.distribution_quantile(spec_emp, 0.5) == 2.0
    assert sm.distribution_quantile(spec_emp, 0.9) == 6.0

    for bad_p in (0.0, 1.0, -0.1, 1.1, float("nan"), True):
        with pytest.raises(ValueError):
            sm.distribution_quantile(spec_ln, bad_p)  # type: ignore[arg-type]


def test_t9_sampling_matches_analytical_cdf_and_moments(token_boundary_models) -> None:
    import random

    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    n_draws = 200_000
    ks_crit = 1.63 / math.sqrt(n_draws)

    for idx, spec in enumerate(
        (
            sm.DistributionSpec(kind="lognormal", parameters=(0.0, 0.6)),
            sm.DistributionSpec(kind="gamma", parameters=(2.0, 3.0)),
            sm.DistributionSpec(kind="weibull", parameters=(2.0, 1.0)),
        )
    ):
        rng = random.Random(20261013 + idx)
        draws = [sm.sample_distribution(spec, rng) for _ in range(n_draws)]
        ks_stat = fx.one_sample_ks_statistic(draws, lambda x_val, _sp=spec: sm.distribution_cdf(_sp, x_val))
        assert ks_stat < ks_crit
        mom = sm.distribution_moments(spec)
        se_mean = fx.batch_means_se(draws)
        assert abs((math.fsum(draws) / n_draws) - mom.mean_s) <= 5.0 * se_mean
        sq_draws = [d * d for d in draws]
        se_second = fx.batch_means_se(sq_draws)
        assert abs((math.fsum(sq_draws) / n_draws) - mom.second_moment_s2) <= 5.0 * se_second

    spec_point = sm.DistributionSpec(kind="point", parameters=(2.5,))
    rng_pt = random.Random(20261088)
    pt_draws = [sm.sample_distribution(spec_point, rng_pt) for _ in range(1_000)]
    assert all(d == 2.5 for d in pt_draws)

    spec_emp = sm.DistributionSpec(
        kind="empirical",
        support=fx.EMPIRICAL_126_SUPPORT,
        probabilities=fx.EMPIRICAL_126_PROBS,
    )
    rng_emp = random.Random(20261099)
    emp_draws = [sm.sample_distribution(spec_emp, rng_emp) for _ in range(n_draws)]
    chi2 = fx.discrete_chi_square_statistic(
        emp_draws, fx.EMPIRICAL_126_SUPPORT, fx.EMPIRICAL_126_PROBS
    )
    assert chi2 <= 13.8155

    # sample_online_service hierarchy test (length PMF chi-square + service mean)
    from analysis.main.length_model import pmf as length_pmf

    _, selection, length, service = token_boundary_models
    x_nat = {
        "input_tokens": 64,
        "task_class": selection[0]["task_class"],
        "generation_mode": "NATURAL_EOS",
    }
    z = {"c_adm": 1, "q_adm": 0}
    rng_onl = random.Random(20261111)
    onl_pairs = [sm.sample_online_service(service, length, x_nat, z, 12, rng_onl) for _ in range(20_000)]
    onl_n_draws = [float(p[0]) for p in onl_pairs]
    onl_draws = [p[1] for p in onl_pairs]
    onl_mom = sm.online_service_moments(service, length, x_nat, z, 12)
    se_onl = fx.batch_means_se(onl_draws)
    assert abs((math.fsum(onl_draws) / len(onl_draws)) - onl_mom.mean_s) <= 5.0 * se_onl

    pmf_probs = length_pmf(length, x_nat, z, 12)
    pos_bins = [float(idx) for idx, p_val in enumerate(pmf_probs) if p_val >= 1e-4]
    pos_probs = [float(p_val) for p_val in pmf_probs if p_val >= 1e-4]
    chi2_n = fx.discrete_chi_square_statistic(onl_n_draws, pos_bins, pos_probs)
    # 1% critical value for df = 12 is 26.2170
    assert chi2_n <= 26.2170

    # Non-positive or non-finite draws must raise CrpsNumericalError
    class _BadZeroRng(random.Random):
        def lognormvariate(self, mu: float, sigma: float) -> float:
            _ = (mu, sigma)
            return 0.0

    class _BadNanRng(random.Random):
        def lognormvariate(self, mu: float, sigma: float) -> float:
            _ = (mu, sigma)
            return float("nan")

    with pytest.raises(sm.CrpsNumericalError):
        sm.sample_distribution(
            sm.DistributionSpec(kind="lognormal", parameters=(0.0, 0.5)),
            _BadZeroRng(1),
        )
    with pytest.raises(sm.CrpsNumericalError):
        sm.sample_distribution(
            sm.DistributionSpec(kind="lognormal", parameters=(0.0, 0.5)),
            _BadNanRng(1),
        )


def test_t9_s0_select_and_fit_strips_q_adm_and_isolates_sequential_rows() -> None:
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    ds = fx.build_synthetic_t9_dataset(seq_rows_per_mode=200, concurrent_rows_per_mode=80)
    row_no_qadm = dict(ds.train_rows[0])
    row_no_qadm.pop("q_adm", None)
    row_no_qadm["request_id"] = "bad-missing-qadm"

    # Inject ineligible rows (c_adm > 1, q_adm > 0, missing q_adm, incomplete, unqualified, SELECTION)
    mixed_rows = list(ds.train_rows) + [
        {**ds.train_rows[0], "request_id": "bad-cadm", "c_adm": 2},
        {**ds.train_rows[0], "request_id": "bad-qadm", "q_adm": 1},
        row_no_qadm,
        {**ds.train_rows[0], "request_id": "bad-incomp", "completed": False},
        {**ds.train_rows[0], "request_id": "bad-unqual", "state_qualified": False},
        {**ds.train_rows[0], "request_id": "bad-sel", "split": "SELECTION"},
    ]
    elig = sm.select_s0_training_rows(mixed_rows)
    assert elig.supported is True
    assert elig.status == "ELIGIBLE"
    assert elig.reason is None
    assert elig.eligible_row_count == 400
    assert elig.eligible_counts_by_mode == {"FIXED_LENGTH": 200, "NATURAL_EOS": 200}
    assert all(
        r["c_adm"] == 1 and r["q_adm"] == 0 and r["arrival_mode"] == "SEQUENTIAL"
        for r in elig.eligible_rows
    )
    assert all(r["request_id"] != "bad-missing-qadm" for r in elig.eligible_rows)

    # FINAL split row must fail closed with FinalSplitLeakageError
    with pytest.raises(sm.FinalSplitLeakageError):
        sm.select_s0_training_rows([*ds.train_rows[:5], {**ds.train_rows[0], "split": "FINAL"}])

    # Winning family with _q must be stripped to base family with uses_q_adm=False
    s0_fit = sm.fit_s0(elig, winning_family="lognormal_q")
    assert s0_fit.status == "FROZEN_S0"
    assert s0_fit.eligibility.supported is True
    assert s0_fit.base_family == "lognormal"
    assert s0_fit.s0_model is not None
    assert s0_fit.s0_model.family == "lognormal"
    assert s0_fit.s0_model.uses_q_adm is False
    assert s0_fit.model_sha256 is not None
    assert s0_fit.training_inventory_sha256 is not None

    # Concurrent service model evaluated at c_adm=4 is significantly slower than isolated S0
    conc_model = sm.fit_service(ds.train_rows, "lognormal_q")
    x_probe = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    s0_mom = sm.service_moments(s0_fit.s0_model, x_probe, {"c_adm": 1, "q_adm": 0}, 32)
    conc_mom = sm.service_moments(conc_model, x_probe, {"c_adm": 4, "q_adm": 2}, 32)
    assert conc_mom.mean_s > 1.5 * s0_mom.mean_s


def test_t9_s0_insufficient_rows_or_out_of_support_marks_unsupported() -> None:
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    ds = fx.build_synthetic_t9_dataset(seq_rows_per_mode=50, concurrent_rows_per_mode=20)
    # Default policy requires 200 rows per mode -> UNSUPPORTED
    s0_insufficient = sm.fit_s0(ds.train_rows, winning_family="gamma_q")
    assert s0_insufficient.status == "UNSUPPORTED"
    assert s0_insufficient.eligibility.supported is False
    assert s0_insufficient.eligibility.status == "UNSUPPORTED"
    assert s0_insufficient.s0_model is None
    assert s0_insufficient.model_sha256 is None
    assert s0_insufficient.training_inventory_sha256 is None
    assert "INSUFFICIENT_SEQUENTIAL_ROWS" in (s0_insufficient.reason or "")

    # With custom policy min_rows_per_mode=40, it succeeds, and support check catches unseen marks
    s0_ok = sm.fit_s0(
        ds.train_rows,
        winning_family="gamma_q",
        policy=sm.S0Policy(min_rows_per_mode=40),
    )
    payload = sm.s0_identity_payload(s0_ok)
    assert sm.is_s0_mark_supported(
        payload,
        generation_mode="FIXED_LENGTH",
        input_tokens=128,
        output_max_tokens=32,
        task_class="SYNTHETIC_RETRIEVAL",
    )
    assert not sm.is_s0_mark_supported(
        payload,
        generation_mode="FIXED_LENGTH",
        input_tokens=1024,
        output_max_tokens=32,
        task_class="SYNTHETIC_RETRIEVAL",
    )


def test_t9_freeze_context_binds_s0_and_queue_policy_and_rejects_tampering() -> None:
    from dataclasses import replace

    import analysis.main.service_model as sm
    from analysis.main.length_model import fit_length
    from tests.analysis import t9_fixtures as fx

    ds = fx.build_synthetic_t9_dataset(seq_rows_per_mode=40, concurrent_rows_per_mode=20)
    contract = sm.AnalysisContract()
    len_model = fit_length(ds.train_rows, contract)
    sel_report = sm.select_service_family(
        ds.train_rows,
        ds.selection_rows,
        families=("token_linear", "lognormal_q"),
        contract=contract,
        length_model=len_model,
    )
    s0_fit = sm.fit_s0(
        ds.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=len_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    q_policy = sm.QueuePolicy(
        final_schedule_sha256_by_run=ds.schedule_sha256_by_run,
    )
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t9_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=q_policy,
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest = sm.freeze_models(
        {"length": len_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx,
    )
    sm.verify_model_manifest(manifest, manifest.manifest_sha256)

    # QUEUE_POLICY_FROZEN_T9 with PENDING_T9 s0_identity must fail closed
    bad_ctx_pending_s0 = replace(
        ctx,
        s0_identity={"status": "PENDING_T9", "model_sha256": None, "training_inventory_sha256": None},
    )
    with pytest.raises(sm.ManifestIntegrityError):
        sm.freeze_models(
            {"length": len_model, "service": sel_report.winning_model},
            sel_report,
            freeze_context=bad_ctx_pending_s0,
        )

    # Tampering with s0_identity weights while keeping model_sha256 must fail closed
    tampered_s0 = copy.deepcopy(dict(ctx.s0_identity))
    tampered_s0["s0_model"]["weights_fixed"][0] += 0.25
    with pytest.raises(sm.ManifestIntegrityError):
        sm.freeze_models(
            {"length": len_model, "service": sel_report.winning_model},
            sel_report,
            freeze_context=replace(ctx, s0_identity=tampered_s0),
        )

    # Tampering with support_marks or training_inventory_sha256 in a frozen manifest must fail verify_model_manifest
    tampered_support = copy.deepcopy(dict(ctx.s0_identity))
    tampered_support["support_marks"].append(["FIXED_LENGTH", 2048, 512])
    tampered_manifest = replace(
        manifest,
        freeze_context=replace(ctx, s0_identity=tampered_support),
    )
    with pytest.raises(sm.ManifestIntegrityError):
        sm.verify_model_manifest(tampered_manifest, manifest.manifest_sha256)

    # Empty source_run_ids or unsorted/duplicate support_marks in FROZEN_S0 must fail closed
    empty_runs_s0 = copy.deepcopy(dict(ctx.s0_identity))
    empty_runs_s0["source_run_ids"] = []
    with pytest.raises(sm.ManifestIntegrityError, match="source_run_ids"):
        sm.freeze_models(
            {"length": len_model, "service": sel_report.winning_model},
            sel_report,
            freeze_context=replace(ctx, s0_identity=empty_runs_s0),
        )

    unsorted_marks_s0 = copy.deepcopy(dict(ctx.s0_identity))
    unsorted_marks_s0["support_marks"] = list(reversed(unsorted_marks_s0["support_marks"]))
    with pytest.raises(sm.ManifestIntegrityError, match="support_marks"):
        sm.freeze_models(
            {"length": len_model, "service": sel_report.winning_model},
            sel_report,
            freeze_context=replace(ctx, s0_identity=unsorted_marks_s0),
        )


def test_t10_uncertainty_policy_freeze_and_tamper_rejection() -> None:
    """T10.3: build_t10_evaluation_policy binds uncertainty_policy into manifest_sha256 and rejects any field tampering."""
    from dataclasses import replace

    import analysis.main.service_model as sm
    from analysis.main.evaluate import evaluate_final
    from analysis.main.length_model import fit_length
    from analysis.main.uncertainty import UncertaintyPolicy
    from tests.analysis import t9_fixtures as fx

    ds = fx.build_synthetic_t9_dataset(seq_rows_per_mode=40, concurrent_rows_per_mode=20)
    contract = sm.AnalysisContract()
    len_model = fit_length(ds.train_rows, contract)
    sel_report = sm.select_service_family(
        ds.train_rows,
        ds.selection_rows,
        families=("token_linear", "lognormal_q"),
        contract=contract,
        length_model=len_model,
    )
    s0_fit = sm.fit_s0(
        ds.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=len_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    q_policy = sm.QueuePolicy(
        final_schedule_sha256_by_run=ds.schedule_sha256_by_run,
    )
    u_policy = UncertaintyPolicy.default()
    src_digests, lock_sha = sm.compute_analysis_source_digests()

    eval_pol = sm.build_t10_evaluation_policy(
        deadlines_s=(0.5, 1.0, 2.0),
        queue_policy=q_policy,
        uncertainty_policy=u_policy,
    )
    assert eval_pol["uncertainty_validation_status"] == "HIERARCHICAL_BOOTSTRAP_T10"
    assert eval_pol["scientific_acceptance"] is False
    assert eval_pol["uncertainty_policy"] == u_policy.to_payload()

    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=eval_pol,
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest = sm.freeze_models(
        {"length": len_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx,
    )
    anchor_sha = manifest.manifest_sha256
    sm.verify_model_manifest(manifest, anchor_sha)

    class UnreadableFinal:
        def __iter__(self):
            raise AssertionError("FINAL records must not be iterated when manifest is tampered")

    # Tampering with B, seed, primary_block_size, interval_level, thresholds, or tail-cell list
    tamper_mutations = [
        ("bootstrap_repetitions", 500),
        ("base_seed", 999999),
        ("primary_block_size", 75),
        ("interval_level", 0.90),
        ("thresholds", {**u_policy.to_payload()["thresholds"], "mean": 0.25}),
        ("tail", {**u_policy.to_payload()["tail"], "tail_cells": ["E3:0.75"]}),
    ]
    for key, bad_val in tamper_mutations:
        bad_eval_pol = copy.deepcopy(dict(eval_pol))
        bad_eval_pol["uncertainty_policy"][key] = bad_val
        bad_manifest = replace(
            manifest,
            freeze_context=replace(ctx, evaluation_policy=bad_eval_pol),
        )
        with pytest.raises(sm.ManifestIntegrityError):
            sm.verify_model_manifest(bad_manifest, anchor_sha)
        with pytest.raises(sm.ManifestIntegrityError):
            evaluate_final(bad_manifest, UnreadableFinal(), expected_manifest_sha256=anchor_sha)

    # D11 / P1-1: analysis/main/uncertainty.py must be bound in REQUIRED_ANALYSIS_SOURCE_FILES
    assert "analysis/main/uncertainty.py" in sm.REQUIRED_ANALYSIS_SOURCE_FILES
    assert "analysis/main/uncertainty.py" in src_digests

    orig_compute = sm.compute_analysis_source_digests
    mutated_live_digests = dict(src_digests)
    mutated_live_digests["analysis/main/uncertainty.py"] = "f" * 64
    sm.compute_analysis_source_digests = lambda project_root=None: (mutated_live_digests, lock_sha)
    try:
        with pytest.raises(sm.ManifestIntegrityError, match="uncertainty.py"):
            sm.verify_model_manifest(manifest, anchor_sha)
        with pytest.raises(sm.ManifestIntegrityError, match="uncertainty.py"):
            evaluate_final(manifest, UnreadableFinal(), expected_manifest_sha256=anchor_sha)
    finally:
        sm.compute_analysis_source_digests = orig_compute
