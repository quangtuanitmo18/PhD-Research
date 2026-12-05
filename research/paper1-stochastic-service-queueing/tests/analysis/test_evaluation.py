from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from analysis.main.evaluate import (
    ManifestIntegrityError,
    check_model_b_escalation_gate,
    evaluate_final,
    evaluate_final_from_files,
    generate_reproducible_tables_and_figures,
    reproduce_package_from_files,
)
from analysis.main.length_model import AnalysisContract, fit_length
from analysis.main.service_model import (
    FROZEN_MANIFEST_SCHEMA_V2,
    ModelManifest,
    freeze_models,
    load_frozen_model_bundle,
    select_service_family,
    write_frozen_model_bundle,
)
from tests.analysis.t8_fixtures import (
    UnreadableFinal,
    make_t8_freeze_context,
    make_t8_freeze_fixture,
)


@pytest.mark.parametrize("field", ["output_tokens", "output_max_tokens"])
def test_closeout_final_rejects_fractional_tokens(field):
    manifest, expected = make_t8_freeze_fixture()
    row = {
        "completed": True, "service_s": 1.0, "wait_s": 0.1,
        "input_tokens": 64, "output_tokens": 3, "output_max_tokens": 8,
        "generation_mode": "NATURAL_EOS", "c_adm": 1, "q_adm": 0,
        "task_class": "SYNTHETIC_RETRIEVAL", field: 3.7,
    }
    with pytest.raises(ValueError, match="integer"):
        evaluate_final(manifest, [{"records": [row]}], expected_manifest_sha256=expected)


def _build_frozen_manifest_fixture() -> tuple[ModelManifest, str]:
    train = []
    selection = []
    for idx in range(18):
        row = {
            "run_id": f"dev-{idx % 3}",
            "split": "TRAIN",
            "generation_mode": "NATURAL_EOS" if idx % 2 else "FIXED_LENGTH",
            "input_tokens": 64,
            "output_max_tokens": 8,
            "output_tokens": 8 if idx % 2 == 0 else 5,
            "c_adm": 1 + (idx % 2),
            "q_adm": 0,
            "task_class": "short_qa",
            "service_s": 0.25 + 0.02 * (idx % 3),
        }
        train.append(row)
        selection.append({**row, "split": "SELECTION"})
    contract = AnalysisContract()
    length_model = fit_length(train, contract)
    sel_report = select_service_family(
        train,
        selection,
        families=("token_linear", "lognormal"),
        contract=contract,
        length_model=length_model,
    )
    ctx = make_t8_freeze_context(
        train,
        selection,
        service_contract=contract,
        length_contract=contract,
        deadlines_s=(0.5, 1.0, 2.0),
    )
    manifest = freeze_models(
        {"length": length_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx,
    )
    return manifest, str(manifest.manifest_sha256)


def test_final_poisoning_does_not_mutate_frozen_manifest_and_mismatch_blocks() -> None:
    manifest, expected_sha = _build_frozen_manifest_fixture()
    before_snapshot = copy.deepcopy(manifest)

    final_bundles = [
        {
            "run_id": "final-e3-r1",
            "stage": "E3",
            "split": "FINAL",
            "Deadlines": [0.5, 1.0, 2.0],
            "records": [
                {
                    "arrival_s": 0.0,
                    "wait_s": 0.0002,
                    "service_s": 0.25,
                    "total_s": 0.2502,
                    "input_tokens": 64,
                    "output_max_tokens": 8,
                    "output_tokens": 6,
                    "c_adm": 1,
                    "q_adm": 0,
                    "generation_mode": "NATURAL_EOS",
                    "task_class": "short_qa",
                    "completed": True,
                },
                {
                    "arrival_s": 0.5,
                    "wait_s": 0.0004,
                    "service_s": 0.28,
                    "total_s": 0.2804,
                    "input_tokens": 64,
                    "output_max_tokens": 8,
                    "output_tokens": 7,
                    "c_adm": 1,
                    "q_adm": 0,
                    "generation_mode": "NATURAL_EOS",
                    "task_class": "short_qa",
                    "completed": True,
                },
            ],
        }
    ]
    report_clean = evaluate_final(manifest, final_bundles, expected_manifest_sha256=expected_sha)

    poisoned_bundles = copy.deepcopy(final_bundles)
    poisoned_bundles[0]["records"][0]["service_s"] = 99.0  # type: ignore[index]
    poisoned_bundles[0]["records"][0]["total_s"] = 99.0  # type: ignore[index]
    report_poisoned = evaluate_final(
        manifest,
        poisoned_bundles,
        expected_manifest_sha256=expected_sha,
    )

    # Frozen manifest is strictly unchanged by FINAL poisoning
    assert manifest == before_snapshot
    assert report_clean.metrics["mean_service_s"] != report_poisoned.metrics["mean_service_s"]
    assert report_clean.validation_scope["manifest_verified"] is True
    assert report_clean.validation_scope["queue_validation_status"] == "PENDING_T9"
    assert report_clean.validation_scope["uncertainty_validation_status"] == "PENDING_T10"
    assert report_clean.validation_scope["scientific_acceptance"] is False

    with pytest.raises(ManifestIntegrityError):
        evaluate_final(manifest, final_bundles, expected_manifest_sha256="0" * 64)


def test_escalation_gate_and_reproducible_tables_generation(tmp_path: Path) -> None:
    from tests.analysis import t10_fixtures

    gate_pass = check_model_b_escalation_gate(
        t10_fixtures.make_selection_evidence_strong_reduction(n_runs=4, n_per_run=200, reduction=0.20)
    )
    assert gate_pass["escalate_to_model_b"] is True
    assert gate_pass["decision"] == "ESCALATION_SUPPORTED"
    assert gate_pass["interval"]["lower"] > 0.0
    assert "ci_lower_bound" not in gate_pass

    gate_no = check_model_b_escalation_gate(
        t10_fixtures.make_selection_evidence_strong_reduction(n_runs=4, n_per_run=200, reduction=0.04)
    )
    assert gate_no["escalate_to_model_b"] is False
    assert gate_no["decision"] == "NOT_SUPPORTED"
    assert "ci_lower_bound" not in gate_no

    with pytest.raises(TypeError, match="sequence"):
        check_model_b_escalation_gate("not-a-sequence")  # type: ignore[arg-type]

    bad_split_rows = t10_fixtures.make_selection_evidence_strong_reduction(n_runs=3, n_per_run=100, reduction=0.20)
    bad_split_rows[0]["split"] = "FINAL"
    with pytest.raises(ValueError, match="SELECTION"):
        check_model_b_escalation_gate(bad_split_rows)

    mixed_cell_rows = t10_fixtures.make_selection_evidence_strong_reduction(n_runs=3, n_per_run=100, reduction=0.20)
    mixed_cell_rows[0]["cell_key"] = "OTHER_CELL"
    with pytest.raises(ValueError, match="cell_key"):
        check_model_b_escalation_gate(mixed_cell_rows)

    manifest, expected_sha = _build_frozen_manifest_fixture()
    final_bundles = [
        {
            "run_id": "final-e3-r1",
            "stage": "E3",
            "split": "FINAL",
            "records": [
                {
                    "arrival_s": 0.0,
                    "wait_s": 0.05,
                    "service_s": 0.25,
                    "total_s": 0.30,
                    "input_tokens": 64,
                    "output_max_tokens": 8,
                    "output_tokens": 6,
                    "c_adm": 1,
                    "q_adm": 0,
                    "generation_mode": "NATURAL_EOS",
                    "task_class": "short_qa",
                    "completed": True,
                }
            ],
        }
    ]
    report = evaluate_final(manifest, final_bundles, expected_manifest_sha256=expected_sha)
    outputs = generate_reproducible_tables_and_figures(report, tmp_path / "results")
    assert outputs["rq_table_json"].is_file()
    assert outputs["rq_table_md"].is_file()
    assert outputs["rq_table_tex"].is_file()
    assert outputs["latency_figure_svg"].is_file()

    reproduced = reproduce_package_from_files(
        outputs["evaluation_report_json"],
        tmp_path / "reproduced-results",
        expected_manifest_sha256=manifest.manifest_sha256,
    )
    assert reproduced["rq_table_tex"].read_bytes() == outputs["rq_table_tex"].read_bytes()
    payload = json.loads(reproduced["rq_table_json"].read_text(encoding="utf-8"))
    assert payload["scope_boundaries"]["lack_of_production_traffic"] is True
    assert all("source_bundle_sha256" in row and "evaluation_digest" in row for row in payload["rq_rows"])
    # Reproducing from saved JSON report alone must mark provenance as render-only, not live model verification
    assert payload["validation_scope"]["manifest_verified"] is False
    assert payload["validation_scope"]["provenance_mode"] == "LEGACY_AUDIT_RENDER_ONLY"


def _build_t9_frozen_manifest_and_dataset():
    import analysis.main.service_model as sm
    from tests.analysis import t9_fixtures as fx

    ds = fx.build_synthetic_t9_dataset(seq_rows_per_mode=40, concurrent_rows_per_mode=20)
    contract = AnalysisContract()
    length_model = fit_length(ds.train_rows, contract)
    sel_report = select_service_family(
        ds.train_rows,
        ds.selection_rows,
        families=("token_linear", "lognormal_q"),
        contract=contract,
        length_model=length_model,
    )
    s0_fit = sm.fit_s0(
        ds.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    q_policy = sm.QueuePolicy(
        mc_replications=25,
        base_seed=20261013,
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
    manifest = freeze_models(
        {"length": length_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx,
    )
    return manifest, str(manifest.manifest_sha256), ds, q_policy


def test_t9_build_queue_scenario_verifies_schedule_sha_and_rejects_mark_mismatch() -> None:
    import analysis.main.evaluate as ev

    _, _, ds, q_policy = _build_t9_frozen_manifest_and_dataset()
    bundle = copy.deepcopy(ds.final_bundles[0])
    scen = ev.build_queue_scenario(bundle, queue_policy=q_policy)
    assert scen.run_id == bundle["run_id"]
    assert scen.arrival_source == "FROZEN_CONCRETE_SCHEDULE"
    assert scen.initial_condition == "FINITE_WINDOW_EMPTY_START"
    assert len(scen.measurement_attempts) == len(bundle["records"])

    # 1. Tampering with a planned_offset_s in planned_schedule invalidates schedule SHA-256 -> ManifestIntegrityError
    bad_sched_bundle = copy.deepcopy(bundle)
    bad_sched_bundle["planned_schedule"][0]["planned_offset_s"] = 0.123456
    with pytest.raises(ManifestIntegrityError, match="schedule"):
        ev.build_queue_scenario(bad_sched_bundle, queue_policy=q_policy)

    # 2. Mismatched prompt mark (input_tokens) between record and frozen schedule -> ManifestIntegrityError
    bad_mark_bundle = copy.deepcopy(bundle)
    bad_mark_bundle["records"][0]["input_tokens"] = 999
    with pytest.raises(ManifestIntegrityError, match="mark"):
        ev.build_queue_scenario(bad_mark_bundle, queue_policy=q_policy)


def test_t9_queue_ladder_is_stratified_and_leakage_free(tmp_path: Path) -> None:
    manifest, expected_sha, ds, _ = _build_t9_frozen_manifest_and_dataset()
    bundles_a = copy.deepcopy(list(ds.final_bundles))
    report_a = evaluate_final(manifest, bundles_a, expected_manifest_sha256=expected_sha)

    assert report_a.schema_version == "paper1-final-evaluation-report-v2"
    assert report_a.validation_scope["queue_validation_status"] == "STRATIFIED_QUEUE_EVALUATED_T9"
    assert report_a.validation_scope["uncertainty_validation_status"] == "PENDING_T10"
    assert report_a.validation_scope["scientific_acceptance"] is False

    # 1. Zero ADEQUATE / INADEQUATE strings anywhere in report v2; adequacy is PENDING_T10
    assert all(v == "PENDING_T10" for v in report_a.adequacy.values())
    serialized_a = json.dumps(
        {
            "adequacy": dict(report_a.adequacy),
            "strata": dict(report_a.strata),
            "service_evaluation": dict(report_a.service_evaluation),
            "queue_evaluation": dict(report_a.queue_evaluation),
            "point_errors": dict(report_a.point_errors),
        },
        sort_keys=True,
    )
    assert '"ADEQUATE"' not in serialized_a
    assert '"INADEQUATE"' not in serialized_a

    # 2. Separate strata for E3 rho=0.40, E3 rho=0.85, E4 PERIODIC_POISSON, and E1 SEQUENTIAL
    strata_by_stage_rho = {
        (s["stratum_key"]["stage"], s["stratum_key"]["arrival_mode"], s["stratum_key"]["rho_target"]): s
        for s in report_a.strata.values()
    }
    assert ("E3", "POISSON_RHO", 0.4) in strata_by_stage_rho
    assert ("E3", "POISSON_RHO", 0.85) in strata_by_stage_rho
    assert ("E4", "PERIODIC_POISSON", 0.6) in strata_by_stage_rho
    assert ("E1", "SEQUENTIAL", None) in strata_by_stage_rho

    s_e3_040 = strata_by_stage_rho[("E3", "POISSON_RHO", 0.4)]
    s_e3_085 = strata_by_stage_rho[("E3", "POISSON_RHO", 0.85)]
    s_e4 = strata_by_stage_rho[("E4", "PERIODIC_POISSON", 0.6)]
    s_e1 = strata_by_stage_rho[("E1", "SEQUENTIAL", None)]

    # E3 POISSON_RHO has stationary Q0 mean and simulated Q1-serial, while Q1-state is UNSUPPORTED_STATE_CONTRACT
    assert s_e3_040["queue_ladder"]["Q0"]["status"] == "STATIONARY_MEAN"
    assert s_e3_040["queue_ladder"]["Q0"]["mean_wait_s"] is not None
    assert s_e3_085["queue_ladder"]["Q0"]["status"] == "STATIONARY_MEAN"
    assert s_e3_085["queue_ladder"]["Q0"]["mean_wait_s"] > s_e3_040["queue_ladder"]["Q0"]["mean_wait_s"]
    assert s_e3_040["queue_ladder"]["Q1-serial"]["status"] == "SIMULATED"
    assert s_e3_040["queue_ladder"]["Q1-state"]["status"] == "UNSUPPORTED_STATE_CONTRACT"
    assert s_e3_040["queue_ladder"]["Q2"]["status"] == "EMPIRICAL_MEASUREMENT"

    # E4 PERIODIC_POISSON has Q0 NOT_APPLICABLE_ARRIVALS, but Q1-serial SIMULATED
    assert s_e4["queue_ladder"]["Q0"]["status"] == "NOT_APPLICABLE_ARRIVALS"
    assert s_e4["queue_ladder"]["Q0"]["mean_wait_s"] is None
    assert s_e4["queue_ladder"]["Q1-serial"]["status"] == "SIMULATED"

    # E1 SEQUENTIAL has Q0 NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL
    assert s_e1["queue_ladder"]["Q0"]["status"] == "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL"

    # Service evaluation reports both mean and median separately (and oracle lognormal mean > median)
    assert (
        s_e3_040["service_evaluation"]["oracle_predicted_mean_s"]
        > s_e3_040["service_evaluation"]["oracle_predicted_median_s"]
    )
    assert (
        s_e3_040["service_evaluation"]["online_predicted_mean_s"]
        != s_e3_040["service_evaluation"]["online_predicted_median_s"]
    )

    # 3. Leakage invariance: mutating FINAL measured outcomes (c_adm, q_adm, wait_s, service_s, total_s, arrival_s, output_tokens)
    # leaves Q0, Q1-serial, and Q1-state predictions 100% byte-identical while changing admission-conditioned service metrics
    bundles_b = copy.deepcopy(list(ds.final_bundles))
    for b in bundles_b:
        for rec in b["records"]:
            rec["c_adm"] = 8
            rec["q_adm"] = 6
            rec["wait_s"] = 42.0
            rec["service_s"] = 9.5
            rec["total_s"] = 51.5
            rec["arrival_s"] = float(rec["arrival_s"]) + 7.77
            if rec["generation_mode"] == "NATURAL_EOS":
                rec["output_tokens"] = 1

    report_b = evaluate_final(manifest, bundles_b, expected_manifest_sha256=expected_sha)
    for strat_id, strat_a in report_a.strata.items():
        strat_b = report_b.strata[strat_id]
        assert strat_a["queue_ladder"]["Q0"] == strat_b["queue_ladder"]["Q0"]
        assert strat_a["queue_ladder"]["Q1-serial"] == strat_b["queue_ladder"]["Q1-serial"]
        assert strat_a["queue_ladder"]["Q1-state"] == strat_b["queue_ladder"]["Q1-state"]
        # Measured Q2 and admission-conditioned service metrics DO change when outcomes change
        if strat_a["stratum_key"]["stage"] == "E3":
            assert strat_a["queue_ladder"]["Q2"]["mean_wait_s"] != strat_b["queue_ladder"]["Q2"]["mean_wait_s"]
            assert (
                strat_a["service_evaluation"]["online_predicted_mean_s"]
                != strat_b["service_evaluation"]["online_predicted_mean_s"]
            )

    # 4. Tables generation writes queue_strata.json and queue_strata.md
    outputs = generate_reproducible_tables_and_figures(report_a, tmp_path / "t9-out")
    assert outputs["queue_strata_json"].is_file()
    assert outputs["queue_strata_md"].is_file()


def _t9_simulated_run_payload(
    *, mean_wait: float, se_wait: float, spread: dict[str, list[float]]
) -> dict[str, object]:
    return {
        "queue_model": "Q1-serial",
        "status": "SIMULATED",
        "regime_label": "FINITE_WINDOW_EMPTY_START",
        "arrival_source": "FROZEN_CONCRETE_SCHEDULE",
        "replications": 200,
        "seed": 20261013,
        "mean_wait_s": mean_wait,
        "p50_wait_s": mean_wait,
        "p95_wait_s": mean_wait,
        "p99_wait_s": mean_wait,
        "mean_total_s": mean_wait + 1.0,
        "p50_total_s": mean_wait + 1.0,
        "p95_total_s": mean_wait + 1.0,
        "p99_total_s": mean_wait + 1.0,
        "mean_service_s": 1.0,
        "miss_prob_by_deadline": {"1": 0.5},
        "reason": None,
        "mc_se_wait_s": se_wait,
        "mc_se_total_s": se_wait,
        "mc_quantile_spread": spread,
    }


def test_t9_multi_run_aggregate_does_not_average_mc_percentile_bounds() -> None:
    import math

    import analysis.main.evaluate as ev

    # Two independent runs whose per-run MC percentile ranges are [1, 96] and [5, 100].
    # Averaging the bounds gives [3, 98], which is NOT a 2.5-97.5% range of the equal-run
    # aggregate (its spread is narrower); the aggregate must therefore not report one.
    spread_a = {"p95_wait_s": [1.0, 96.0]}
    spread_b = {"p95_wait_s": [5.0, 100.0]}
    run_a = _t9_simulated_run_payload(mean_wait=10.0, se_wait=0.3, spread=spread_a)
    run_b = _t9_simulated_run_payload(mean_wait=20.0, se_wait=0.4, spread=spread_b)
    snapshot = copy.deepcopy([run_a, run_b])

    agg = ev._average_queue_predictions([run_a, run_b], ["run-a", "run-b"])

    assert [run_a, run_b] == snapshot  # inputs not mutated
    assert agg["mc_quantile_spread"] is None
    assert agg["mc_quantile_spread_status"] == "NOT_SUPPORTED_MULTI_RUN_AGGREGATE"
    assert agg["mc_quantile_spread_reason"]
    assert agg["per_run_mc_quantile_spread"] == {"run-a": spread_a, "run-b": spread_b}
    assert agg["run_ids"] == ["run-a", "run-b"]
    assert agg["mean_wait_s"] == pytest.approx(15.0)
    # SE of the equal-run mean of independent run means: sqrt(sum se_i^2) / k
    assert agg["mc_se_wait_s"] == pytest.approx(math.sqrt(0.3**2 + 0.4**2) / 2.0)
    assert agg["mc_se_total_s"] == pytest.approx(0.25)
    json.dumps(agg, sort_keys=True)  # serializable

    # Single run keeps its own MC spread unchanged.
    single = ev._average_queue_predictions([run_a], ["run-a"])
    assert single["mc_quantile_spread"] == spread_a

    # Mismatched run_ids length is rejected.
    with pytest.raises(ValueError, match="run_ids"):
        ev._average_queue_predictions([run_a, run_b], ["run-a"])


def test_t9_evaluate_final_keeps_per_run_mc_spread_for_multi_run_stratum() -> None:
    manifest, expected_sha, ds, _ = _build_t9_frozen_manifest_and_dataset()
    report = evaluate_final(
        manifest, copy.deepcopy(list(ds.final_bundles)), expected_manifest_sha256=expected_sha
    )
    multi = [
        s
        for s in report.strata.values()
        if len(s["run_ids"]) > 1 and s["queue_ladder"]["Q1-serial"]["status"] == "SIMULATED"
    ]
    assert multi, "fixture must contain at least one simulated multi-run stratum"
    for stratum in multi:
        q1 = stratum["queue_ladder"]["Q1-serial"]
        assert q1["mc_quantile_spread"] is None
        assert q1["mc_quantile_spread_status"] == "NOT_SUPPORTED_MULTI_RUN_AGGREGATE"
        per_run = q1["per_run_mc_quantile_spread"]
        assert sorted(per_run) == sorted(stratum["run_ids"])
        for spread in per_run.values():
            assert spread
            for lo, hi in spread.values():
                assert lo <= hi


def test_t9_predicted_mean_service_equals_lognormal_mean_not_median_and_status_boundaries() -> None:
    import math

    import analysis.main.service_model as sm

    manifest, expected_sha, ds, q_policy = _build_t9_frozen_manifest_and_dataset()

    # 1. Lognormal fixture with sigma=1.0 on FIXED_LENGTH: predicted_mean_service_s / predicted_median_service_s == exp(0.5)
    sigma1_service = replace(manifest.service_model, dispersion=1.0)
    sigma1_sel = replace(manifest.selection_report, winning_model=sigma1_service)
    sigma1_manifest = freeze_models(
        {"length": manifest.length_model, "service": sigma1_service},
        sigma1_sel,
        freeze_context=manifest.freeze_context,
    )
    e1_bundle = copy.deepcopy(ds.final_bundles[-1])
    for rec in e1_bundle["records"]:
        rec["generation_mode"] = "FIXED_LENGTH"
        rec["output_tokens"] = rec["output_max_tokens"]
        rec["wait_s"] = 0.0002  # < 1 ms near-zero reference
    for s_row in e1_bundle["planned_schedule"]:
        s_row["generation_mode"] = "FIXED_LENGTH"
    from analysis.main.evaluate import canonical_schedule_rows_sha256

    new_e1_sha = canonical_schedule_rows_sha256(e1_bundle["planned_schedule"])
    e1_bundle["schedule_sha256"] = new_e1_sha
    upd_sched_sha = sm.QueuePolicy(
        mc_replications=q_policy.mc_replications,
        base_seed=q_policy.base_seed,
        final_schedule_sha256_by_run={
            **q_policy.final_schedule_sha256_by_run,
            e1_bundle["run_id"]: new_e1_sha,
        },
    )
    sigma1_ctx = replace(
        manifest.freeze_context,
        evaluation_policy=sm.build_t9_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=upd_sched_sha,
        ),
    )
    sigma1_manifest = freeze_models(
        {"length": manifest.length_model, "service": sigma1_service},
        sigma1_sel,
        freeze_context=sigma1_ctx,
    )
    rep_sigma1 = evaluate_final(
        sigma1_manifest,
        [e1_bundle],
        expected_manifest_sha256=str(sigma1_manifest.manifest_sha256),
    )
    strat_sigma1 = next(iter(rep_sigma1.strata.values()))
    pred_mean = strat_sigma1["service_evaluation"]["predicted_mean_service_s"]
    pred_med = strat_sigma1["service_evaluation"]["predicted_median_service_s"]
    assert pred_mean / pred_med == pytest.approx(math.exp(0.5), rel=1e-12)

    # 2. Generator-limited bundle retains predictions and records GENERATOR_LIMITED_ARRIVALS limitation
    gen_lim_bundle = copy.deepcopy(ds.final_bundles[0])
    gen_lim_bundle["generator_limited"] = True
    for rec in gen_lim_bundle["records"]:
        rec["wait_s"] = 0.0002  # < 1 ms near-zero reference
    rep_gen_lim = evaluate_final(manifest, [gen_lim_bundle], expected_manifest_sha256=expected_sha)
    strat_gen = next(iter(rep_gen_lim.strata.values()))
    assert "GENERATOR_LIMITED_ARRIVALS" in strat_gen["limitations"]
    assert strat_gen["queue_ladder"]["Q0"]["status"] == "STATIONARY_MEAN"
    assert strat_gen["point_errors"]["q0_mean_wait"]["near_zero_reference"] is True
    assert strat_gen["point_errors"]["q0_mean_wait"]["error_kind"] == "ABSOLUTE_NEAR_ZERO"

    # 3. S0 UNSUPPORTED -> Q0 and Q1-serial are UNSUPPORTED_S0 with mean_wait_s=None
    unsup_s0_fit = sm.fit_s0(
        ds.train_rows[:10],
        winning_family=manifest.selection_report.winning_family,
        contract=AnalysisContract(),
        length_model=manifest.length_model,
        policy=sm.S0Policy(min_rows_per_mode=200),
    )
    assert unsup_s0_fit.status == "UNSUPPORTED"
    unsup_ctx = replace(
        manifest.freeze_context,
        s0_identity=sm.s0_identity_payload(unsup_s0_fit),
    )
    unsup_manifest = freeze_models(
        {"length": manifest.length_model, "service": manifest.service_model},
        manifest.selection_report,
        freeze_context=unsup_ctx,
    )
    rep_unsup = evaluate_final(
        unsup_manifest,
        [copy.deepcopy(ds.final_bundles[0])],
        expected_manifest_sha256=str(unsup_manifest.manifest_sha256),
    )
    strat_unsup = next(iter(rep_unsup.strata.values()))
    assert strat_unsup["queue_ladder"]["Q0"]["status"] == "UNSUPPORTED_S0"
    assert strat_unsup["queue_ladder"]["Q0"]["mean_wait_s"] is None
    assert strat_unsup["queue_ladder"]["Q1-serial"]["status"] == "UNSUPPORTED_S0"
    assert strat_unsup["queue_ladder"]["Q1-serial"]["mean_wait_s"] is None

    # 4. Tampering queue_policy or s0_identity in frozen manifest blocks before touching UnreadableFinal
    tampered_ctx = replace(
        manifest.freeze_context,
        s0_identity={**dict(manifest.freeze_context.s0_identity), "eligible_sample_count": 999},
    )
    with pytest.raises(ManifestIntegrityError):
        evaluate_final(
            replace(manifest, freeze_context=tampered_ctx),
            UnreadableFinal(),  # type: ignore[arg-type]
            expected_manifest_sha256=expected_sha,
        )


def test_t8_bad_anchor_does_not_touch_final() -> None:
    manifest, _ = make_t8_freeze_fixture()
    with pytest.raises(ManifestIntegrityError):
        evaluate_final(
            manifest,
            UnreadableFinal(),  # type: ignore[arg-type]
            expected_manifest_sha256="0" * 64,
        )


def test_t8_missing_anchor_or_tampered_manifest_or_deadline_override_never_touches_final() -> None:
    manifest, expected_sha = make_t8_freeze_fixture()

    # Missing expected_manifest_sha256 keyword argument raises TypeError before touching UnreadableFinal
    with pytest.raises(TypeError):
        evaluate_final(manifest, UnreadableFinal())  # type: ignore[call-arg, arg-type]

    # Tampered model field with stale SHA raises before touching UnreadableFinal
    tampered_service = replace(
        manifest.service_model,
        dispersion=manifest.service_model.dispersion + 0.25,
    )
    with pytest.raises(ManifestIntegrityError):
        evaluate_final(
            replace(manifest, service_model=tampered_service),
            UnreadableFinal(),  # type: ignore[arg-type]
            expected_manifest_sha256=expected_sha,
        )

    # Deadline override mismatching frozen policy raises before touching UnreadableFinal
    with pytest.raises(ManifestIntegrityError, match="deadlines"):
        evaluate_final(
            manifest,
            UnreadableFinal(),  # type: ignore[arg-type]
            expected_manifest_sha256=expected_sha,
            deadlines=(0.5, 1.0, 5.0),
        )


def test_t8_atomic_freeze_bundle_roundtrip_and_tamper_blocks_final_file_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest, expected_manifest_sha = make_t8_freeze_fixture()
    bundle_dir = tmp_path / "frozen-bundle-v2"
    written = write_frozen_model_bundle(manifest, bundle_dir)

    manifest_path = Path(written["manifest_path"])
    receipt_path = Path(written["receipt_path"])
    expected_receipt_sha = str(written["receipt_sha256"])

    assert manifest_path.is_file()
    assert receipt_path.is_file()

    # Refuses to overwrite existing bundle_dir and preserves bytes
    orig_manifest_bytes = manifest_path.read_bytes()
    orig_receipt_bytes = receipt_path.read_bytes()
    with pytest.raises(ManifestIntegrityError, match="overwrite"):
        write_frozen_model_bundle(manifest, bundle_dir)
    assert manifest_path.read_bytes() == orig_manifest_bytes
    assert receipt_path.read_bytes() == orig_receipt_bytes

    loaded_manifest, loaded_sha = load_frozen_model_bundle(
        manifest_path,
        receipt_path,
        expected_receipt_sha256=expected_receipt_sha,
    )
    assert loaded_sha == expected_manifest_sha
    assert loaded_manifest == manifest

    final_file = tmp_path / "synthetic-final-bundle.json"
    final_file.write_text(
        json.dumps(
            {
                "run_id": "final-syn-1",
                "stage": "E3",
                "split": "FINAL",
                "Deadlines": [0.5, 1.0, 2.0],
                "records": [
                    {
                        "arrival_s": 0.0,
                        "wait_s": 0.0003,
                        "service_s": 0.26,
                        "total_s": 0.2603,
                        "input_tokens": 64,
                        "output_max_tokens": 8,
                        "output_tokens": 6,
                        "c_adm": 1,
                        "q_adm": 0,
                        "generation_mode": "NATURAL_EOS",
                        "task_class": "SYNTHETIC_RETRIEVAL",
                        "completed": True,
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Valid round-trip evaluation from files
    report = evaluate_final_from_files(
        manifest_path,
        receipt_path,
        [final_file],
        expected_receipt_sha256=expected_receipt_sha,
    )
    assert report.manifest_sha256 == expected_manifest_sha
    assert report.validation_scope["manifest_verified"] is True
    assert report.validation_scope["manifest_schema_version"] == FROZEN_MANIFEST_SCHEMA_V2
    assert report.validation_scope["queue_validation_status"] == "PENDING_T9"
    assert report.validation_scope["uncertainty_validation_status"] == "PENDING_T10"
    assert report.validation_scope["scientific_acceptance"] is False

    # Spy on Path.open specifically for final_file while keeping manifest/receipt IO completely real
    orig_open = Path.open
    final_open_calls: list[Path] = []

    def _spied_open(self: Path, *args: object, **kwargs: object) -> object:
        if self.resolve() == final_file.resolve():
            final_open_calls.append(self)
        return orig_open(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "open", _spied_open)

    # 1. Wrong external receipt SHA blocks before opening final_file
    with pytest.raises(ManifestIntegrityError):
        evaluate_final_from_files(
            manifest_path,
            receipt_path,
            [final_file],
            expected_receipt_sha256="f" * 64,
        )
    assert final_open_calls == []

    # 2. Tamper manifest.json on disk -> blocks before opening final_file
    tampered_m_obj = json.loads(orig_manifest_bytes.decode("utf-8"))
    tampered_m_obj["service_model"]["dispersion"] = 0.99
    manifest_path.write_text(json.dumps(tampered_m_obj) + "\n", encoding="utf-8")
    with pytest.raises(ManifestIntegrityError):
        evaluate_final_from_files(
            manifest_path,
            receipt_path,
            [final_file],
            expected_receipt_sha256=expected_receipt_sha,
        )
    assert final_open_calls == []
    manifest_path.write_bytes(orig_manifest_bytes)

    # 3. Both manifest and receipt replaced with a different frozen bundle, but original expected_receipt_sha retained
    alt_manifest, _ = make_t8_freeze_fixture(deadlines_s=(0.5, 1.0, 4.0))
    alt_dir = tmp_path / "alt-bundle"
    write_frozen_model_bundle(alt_manifest, alt_dir)
    with pytest.raises(ManifestIntegrityError):
        evaluate_final_from_files(
            alt_dir / "manifest.json",
            alt_dir / "freeze-receipt.json",
            [final_file],
            expected_receipt_sha256=expected_receipt_sha,
        )
    assert final_open_calls == []

    # 4. Duplicate JSON keys in receipt or manifest -> rejected before opening final_file
    dup_receipt_path = tmp_path / "dup-receipt.json"
    dup_receipt_path.write_text(
        '{"schema_version":"paper1-model-freeze-receipt-v1","schema_version":"dup"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ManifestIntegrityError, match="duplicate JSON key"):
        evaluate_final_from_files(
            manifest_path,
            dup_receipt_path,
            [final_file],
            expected_receipt_sha256=expected_receipt_sha,
        )
    assert final_open_calls == []

    # 5. Symlink manifest path -> rejected before opening final_file
    sym_manifest = tmp_path / "symlink-manifest.json"
    sym_manifest.symlink_to(manifest_path)
    with pytest.raises(ManifestIntegrityError, match="symlink"):
        evaluate_final_from_files(
            sym_manifest,
            receipt_path,
            [final_file],
            expected_receipt_sha256=expected_receipt_sha,
        )
    assert final_open_calls == []


def test_receipt_v2_commits_to_the_sealed_final_digest(tmp_path: Path) -> None:
    # sample-size record 2026-12-04 §6D.2 a
    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    v1 = write_frozen_model_bundle(manifest, tmp_path / "v1")
    assert v1["receipt"]["schema_version"] == "paper1-model-freeze-receipt-v1"
    assert "sealed_final_inventory_sha256" not in v1["receipt"]
    v2 = write_frozen_model_bundle(manifest, tmp_path / "v2", sealed_final_inventory_sha256="d" * 64)
    assert v2["receipt"]["schema_version"] == "paper1-model-freeze-receipt-v2"
    assert v2["receipt"]["sealed_final_inventory_sha256"] == "d" * 64
    assert v2["receipt_sha256"] != v1["receipt_sha256"]
    load_frozen_model_bundle(v2["manifest_path"], v2["receipt_path"], expected_receipt_sha256=v2["receipt_sha256"])
    body = json.loads(Path(v2["receipt_path"]).read_text())
    body["sealed_final_inventory_sha256"] = "e" * 64
    Path(v2["receipt_path"]).write_text(json.dumps(body))
    with pytest.raises(ManifestIntegrityError, match="receipt_sha256"):
        load_frozen_model_bundle(v2["manifest_path"], v2["receipt_path"], expected_receipt_sha256=v2["receipt_sha256"])
    with pytest.raises(ManifestIntegrityError):
        write_frozen_model_bundle(manifest, tmp_path / "bad", sealed_final_inventory_sha256="xyz")


def test_pod_verifier_is_v1_only(tmp_path: Path) -> None:
    # sample-size record 2026-12-04 §6D.2 a: under (e) no pod path reads an MF receipt (plan A1);
    # this pin keeps that boundary visible: the pod verifier accepts only the v1 receipt.
    from paper1.nvidia_evidence import verify_final_model_freeze_bundle

    manifest, _ = make_t8_freeze_fixture(families=("lognormal",))
    v2 = write_frozen_model_bundle(manifest, tmp_path / "v2", sealed_final_inventory_sha256="d" * 64)
    with pytest.raises(ValueError, match="keys mismatch"):
        verify_final_model_freeze_bundle(
            manifest_path=Path(v2["manifest_path"]),
            receipt_path=Path(v2["receipt_path"]),
        )


def test_t10_model_b_escalation_gate_cluster_rules_and_r20_counterexample() -> None:
    from tests.analysis import t10_fixtures

    # 1. §6 R20 counterexample: A=(1e-6, 1, 1, 1), B=(0, 0.999, 0.999, 0.999) -> NOT_SUPPORTED
    r20_rows = t10_fixtures.make_selection_evidence_r20_counterexample(n_per_run=200)
    res_r20 = check_model_b_escalation_gate(r20_rows)
    assert res_r20["decision"] == "NOT_SUPPORTED"
    assert res_r20["escalate_to_model_b"] is False
    assert res_r20["point_relative_crps_reduction"] == pytest.approx(0.0010, abs=1e-4)
    assert "ci_lower_bound" not in res_r20
    assert res_r20["n_clusters"] == 4
    assert res_r20["n_usable"] == 2000

    # 2. Flat lists without run_id or old keyword arguments raise ValueError / TypeError
    with pytest.raises((ValueError, TypeError)):
        check_model_b_escalation_gate([1.0, 1.0, 1.0, 1.0])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="run_id"):
        check_model_b_escalation_gate(
            [{"crps_model_a": 1.0, "crps_model_b": 0.8}, {"crps_model_a": 1.0, "crps_model_b": 0.8}]
        )

    # 3. Fewer than 3 selection runs -> INCONCLUSIVE (INSUFFICIENT_CLUSTERS)
    two_run_rows = t10_fixtures.make_selection_evidence_strong_reduction(
        n_runs=2, n_per_run=200, reduction=0.25
    )
    res_two = check_model_b_escalation_gate(two_run_rows)
    assert res_two["decision"] == "INCONCLUSIVE"
    assert res_two["escalate_to_model_b"] is False
    assert "INSUFFICIENT_CLUSTERS" in res_two["flags"]

    # 4. Missing split, negative attempt_index, or duplicate attempt_index in selection rows must raise ValueError
    missing_split = t10_fixtures.make_selection_evidence_strong_reduction(n_runs=3, n_per_run=100)
    missing_split[0].pop("split")
    with pytest.raises(ValueError, match="split"):
        check_model_b_escalation_gate(missing_split)

    neg_att = t10_fixtures.make_selection_evidence_strong_reduction(n_runs=3, n_per_run=100)
    neg_att[0]["attempt_index"] = -1
    with pytest.raises(ValueError, match="attempt_index"):
        check_model_b_escalation_gate(neg_att)

    dup_att = t10_fixtures.make_selection_evidence_strong_reduction(n_runs=3, n_per_run=100)
    dup_att[1]["attempt_index"] = dup_att[0]["attempt_index"]
    with pytest.raises(ValueError, match="attempt_index"):
        check_model_b_escalation_gate(dup_att)


def _build_t10_synthetic_run_bundle(
    *,
    run_id: str,
    stage: str,
    arrival_mode: str,
    rho_target: float | None,
    planned_rate_rps: float,
    n_records: int,
    q1_pred: dict[str, object] | None,
    pred_service_mean_s: float,
    pred_service_q10_s: float,
    pred_service_q90_s: float,
    wait_scale: float = 1.0,
    service_scale: float = 1.0,
    run_offset_fraction: float = 0.0,
    unresolved_count: int = 0,
    rng_seed: int = 100,
) -> tuple[dict[str, object], str]:
    import math
    import random

    from analysis.main.evaluate import canonical_schedule_rows_sha256

    rng = random.Random(rng_seed)
    sched_rows: list[dict[str, object]] = []
    records: list[dict[str, object]] = []

    target_mean_w = (
        float(q1_pred["mean_wait_s"]) * wait_scale * (1.0 + run_offset_fraction)
        if q1_pred is not None and q1_pred.get("mean_wait_s") is not None
        else 0.0002 * (1.0 + 0.1 * run_offset_fraction)
    )
    target_mean_s = pred_service_mean_s * service_scale * (1.0 + 0.15 * run_offset_fraction)
    sigma_s = max(
        0.02,
        (math.log(max(1e-6, pred_service_q90_s)) - math.log(max(1e-6, pred_service_q10_s)))
        / (2.0 * 1.2815515655446004),
    )
    mu_s = math.log(max(1e-6, target_mean_s)) - 0.5 * sigma_s * sigma_s

    dt = 1.0 / max(0.1, planned_rate_rps)
    cur_off = 0.0
    for idx in range(n_records):
        req_id = f"{run_id}-req-{idx:05d}"
        if idx == 0:
            off_s = 0.0
        elif arrival_mode in ("POISSON_RHO", "PERIODIC_POISSON"):
            cur_off += rng.expovariate(max(0.1, planned_rate_rps))
            off_s = round(cur_off, 6)
        else:
            off_s = round(idx * dt, 6)
        sched_rows.append(
            {
                "attempt_index": idx,
                "request_id": req_id,
                "phase": "MEASUREMENT",
                "planned_offset_s": off_s,
                "input_tokens": 128,
                "output_max_tokens": 32,
                "task_class": "SYNTHETIC_RETRIEVAL",
                "generation_mode": "FIXED_LENGTH",
            }
        )
        is_completed = idx < (n_records - unresolved_count)
        # Smooth block-correlated modulation around target_mean_w and target_mean_s
        wave = 1.0 + 0.03 * math.sin(2.0 * math.pi * idx / 75.0)
        w_val = max(0.0, target_mean_w * wave)
        z_norm = rng.gauss(0.0, 1.0)
        s_val = math.exp(mu_s + sigma_s * z_norm)
        t_val = w_val + s_val
        records.append(
            {
                "attempt_index": idx,
                "request_id": req_id,
                "arrival_s": off_s,
                "wait_s": w_val,
                "service_s": s_val,
                "total_s": t_val,
                "input_tokens": 128,
                "output_max_tokens": 32,
                "output_tokens": 32,
                "c_adm": 1,
                "q_adm": 0,
                "generation_mode": "FIXED_LENGTH",
                "task_class": "SYNTHETIC_RETRIEVAL",
                "completed": is_completed,
            }
        )

    sched_sha = canonical_schedule_rows_sha256(sched_rows)
    bundle: dict[str, object] = {
        "run_id": run_id,
        "model_id": "main7b",
        "stage": stage,
        "arrival_mode": arrival_mode,
        "generation_mode": "FIXED_LENGTH",
        # D-R2: open-loop E3/E4 bundles name their workload
        **({"workload_id": "MIX1"} if stage in ("E3", "E4") else {}),
        "rho_target": rho_target,
        "planned_rate_rps": planned_rate_rps,
        "split": "FINAL",
        "Deadlines": [0.5, 1.0, 2.0],
        "schedule_sha256": sched_sha,
        "planned_schedule": sched_rows,
        "records": records,
        # Gap 8B (8B-1): verified drained empty start of the synthetic run.
        "drain_evidence": {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0},
    }
    return bundle, sched_sha


def test_t10_t9_manifest_produces_byte_identical_v2_report(tmp_path: Path) -> None:
    manifest_t9, expected_sha_t9, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    bundles = copy.deepcopy(list(ds_t9.final_bundles))
    report_v2 = evaluate_final(manifest_t9, bundles, expected_manifest_sha256=expected_sha_t9)

    assert report_v2.schema_version == "paper1-final-evaluation-report-v2"
    assert report_v2.validation_scope["uncertainty_validation_status"] == "PENDING_T10"
    assert "mean_total_s" in report_v2.bootstrap_ci
    assert "legacy_pooled_block_bootstrap_mean_total_s" in report_v2.bootstrap_ci

    out_v2 = generate_reproducible_tables_and_figures(report_v2, tmp_path / "v2-out")
    assert "adequacy_cells_json" not in out_v2
    assert "adequacy_cells_md" not in out_v2

    # P2-2: Byte-for-byte comparison against pre-T10 T9 v2 golden output
    golden_path = Path(__file__).resolve().parent / "fixtures" / "t9_v2_report_golden.json"
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    assert json.loads(json.dumps(report_v2.bootstrap_ci)) == golden["bootstrap_ci"]
    actual_eval_text = out_v2["evaluation_report_json"].read_text(encoding="utf-8")
    expected_eval_text = str(golden["evaluation_report_json_text"]).replace(
        str(golden["manifest_sha256"]),
        expected_sha_t9,
    )
    assert actual_eval_text.encode("utf-8") == expected_eval_text.encode("utf-8")


def test_t10_report_v3_two_regime_intervals_labels_and_leakage_invariance(tmp_path: Path) -> None:
    import math

    import analysis.main.service_model as sm
    from analysis.main.queue_models import simulate_scenario_serial
    from analysis.main.uncertainty import UncertaintyPolicy

    _, _, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds_t9.train_rows, contract)
    sel_report = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    base_svc = sel_report.winning_model
    s0_fit = sm.fit_s0(
        ds_t9.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    s0_model = s0_fit.s0_model
    assert s0_model is not None

    x_fixed = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    z_fixed = {"c_adm": 1, "q_adm": 0}
    pred_es, _ = sm.online_service_moments(base_svc, length_model, x_fixed, z_fixed, 32)
    specs, _ = sm.online_mixture_components(base_svc, length_model, x_fixed, z_fixed, 32)
    q10_s = sm.distribution_quantile(specs[0], 0.10)
    q90_s = sm.distribution_quantile(specs[0], 0.90)

    # First create schedules for 4 cells x 3 runs:
    # 1. E3 rho=0.40 (3 runs x 2000 completions, calibrated within tolerance -> PASS / ADEQUATE_IN_DECLARED_REGION)
    # 2. E3 rho=0.85 (3 runs x 2000 completions, +30% wait/service bias -> FAIL / NOT_ADEQUATE)
    # 3. E4 PERIODIC_POISSON (3 runs x 10000 completions, tail cell with wide between-run spread -> INCONCLUSIVE)
    # 4. E1 SEQUENTIAL (3 runs x 2000 completions, queue NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL, service PASS)
    prelim_bundles: list[dict[str, object]] = []
    sched_map: dict[str, str] = {}

    cell_configs = [
        ("e3_r040", "E3", "POISSON_RHO", 0.40, 0.40 / pred_es, 2000, 1.0, 1.0, (-0.015, 0.0, 0.015)),
        ("e3_r085", "E3", "POISSON_RHO", 0.85, 0.85 / pred_es, 2000, 1.35, 1.35, (0.0, 0.01, 0.02)),
        ("e4_tail", "E4", "PERIODIC_POISSON", 0.60, 0.60 / pred_es, 10000, 1.0, 1.0, (0.0, 0.0, 0.0)),
        ("e1_seq", "E1", "SEQUENTIAL", None, 0.20 / pred_es, 2000, 1.0, 1.0, (-0.01, 0.0, 0.01)),
    ]
    prefix_seed_offset = {"e3_r040": 0, "e3_r085": 10, "e4_tail": 20, "e1_seq": 30}

    for prefix, stage, arr_mode, rho_val, lam_rps, n_rec, w_scale, s_scale, run_offsets in cell_configs:
        for r_idx, r_off in enumerate(run_offsets):
            run_id = f"final_{prefix}_r{r_idx + 1}"
            b_tmp, sha_tmp = _build_t10_synthetic_run_bundle(
                run_id=run_id,
                stage=stage,
                arrival_mode=arr_mode,
                rho_target=rho_val,
                planned_rate_rps=lam_rps,
                n_records=n_rec,
                q1_pred=None,
                pred_service_mean_s=pred_es,
                pred_service_q10_s=q10_s,
                pred_service_q90_s=q90_s,
                wait_scale=w_scale,
                service_scale=s_scale,
                run_offset_fraction=r_off,
                rng_seed=500 + r_idx + prefix_seed_offset[prefix],
            )
            prelim_bundles.append(b_tmp)
            sched_map[run_id] = sha_tmp

    q_policy = sm.QueuePolicy(
        mc_replications=80,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )
    # Calibrate E3 rho=0.40 observed records to match simulated Q1-serial and Q0 predictions closely
    import analysis.main.evaluate as ev
    from analysis.main.queue_models import q0_mg1

    final_bundles: list[dict[str, object]] = []
    for b_tmp in prelim_bundles:
        run_id = str(b_tmp["run_id"])
        stage = str(b_tmp["stage"])
        if run_id.startswith("final_e3_r040"):
            sc = ev.build_queue_scenario(b_tmp, queue_policy=q_policy)
            es0, es2_0 = sm.online_service_moments(s0_model, length_model, x_fixed, z_fixed, 32)
            q0_res = q0_mg1(sc.planned_rate_rps or 1.0, es0, es2_0, arrival_mode=sc.arrival_mode, s0_supported=True)

            def _s0_samp(att, rng_i, _m=s0_model, _l=length_model):
                _, sd = sm.sample_online_service(
                    _m, _l, {"input_tokens": att.input_tokens, "task_class": att.task_class, "generation_mode": att.generation_mode}, {"c_adm": 1, "q_adm": 0}, att.output_max_tokens, rng_i
                )
                return float(sd)

            q1_res = simulate_scenario_serial(sc, _s0_samp, policy=q_policy, deadlines_s=(0.5, 1.0, 2.0)).to_payload()
            # Align E3 rho=0.40 wait/total distribution closely with Q1-serial and Q0 within +-3%
            r_idx = int(run_id[-1]) - 1
            r_shift = (-0.015, 0.0, 0.015)[r_idx]
            w_mean_target = 0.5 * (float(q1_res["mean_wait_s"]) + float(q0_res.mean_wait_s or q1_res["mean_wait_s"])) * (1.0 + r_shift)
            w_p95_target = float(q1_res["p95_wait_s"]) * (1.0 + r_shift)
            raw_50 = [0.0] * 24 + [(-math.log(1.0 - (k - 24 + 0.5) / 26.0)) for k in range(24, 50)]
            scale_p95 = w_p95_target / (0.5 * (raw_50[47] + raw_50[48]))
            vals_50 = [v * scale_p95 for v in raw_50]
            diff_mean = w_mean_target - (sum(vals_50) / 50.0)
            for k in range(24, 45):
                vals_50[k] = max(0.0, vals_50[k] + diff_mean * (50.0 / 21.0))
            recs = list(b_tmp["records"])  # type: ignore[arg-type]
            for idx, rec in enumerate(recs):
                w_v = vals_50[idx % 50]
                rec["wait_s"] = w_v
                rec["total_s"] = w_v + float(rec["service_s"])
        elif run_id.startswith("final_e4_tail"):
            sc = ev.build_queue_scenario(b_tmp, queue_policy=q_policy)

            def _s0_samp_e4(att, rng_i, _m=s0_model, _l=length_model):
                _, sd = sm.sample_online_service(
                    _m, _l, {"input_tokens": att.input_tokens, "task_class": att.task_class, "generation_mode": att.generation_mode}, {"c_adm": 1, "q_adm": 0}, att.output_max_tokens, rng_i
                )
                return float(sd)

            q1_res_e4 = simulate_scenario_serial(sc, _s0_samp_e4, policy=q_policy, deadlines_s=(0.5, 1.0, 2.0)).to_payload()
            r_idx = int(run_id[-1]) - 1
            e4_scale = (0.72, 1.00, 1.35)[r_idx]
            w_mean_e4 = float(q1_res_e4["mean_wait_s"]) * e4_scale
            w_p95_e4 = float(q1_res_e4["p95_wait_s"]) * e4_scale
            raw_50 = [0.0] * 24 + [(-math.log(1.0 - (k - 24 + 0.5) / 26.0)) for k in range(24, 50)]
            scale_p95 = w_p95_e4 / (0.5 * (raw_50[47] + raw_50[48]))
            vals_50 = [v * scale_p95 for v in raw_50]
            diff_mean = w_mean_e4 - (sum(vals_50) / 50.0)
            for k in range(24, 45):
                vals_50[k] = max(0.0, vals_50[k] + diff_mean * (50.0 / 21.0))
            for idx, rec in enumerate(b_tmp["records"]):  # type: ignore[arg-type]
                rec["service_s"] = float(rec["service_s"]) * e4_scale
                rec["wait_s"] = vals_50[idx % 50]
                rec["total_s"] = float(rec["wait_s"]) + float(rec["service_s"])
        final_bundles.append(b_tmp)

    u_policy = UncertaintyPolicy()
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx_t10 = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=q_policy,
            uncertainty_policy=u_policy,
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest_t10 = freeze_models(
        {"length": length_model, "service": base_svc},
        sel_report,
        freeze_context=ctx_t10,
    )
    expected_sha_t10 = str(manifest_t10.manifest_sha256)

    report_v3 = evaluate_final(
        manifest_t10,
        copy.deepcopy(final_bundles),
        expected_manifest_sha256=expected_sha_t10,
    )

    assert report_v3.schema_version == "paper1-final-evaluation-report-v3"
    assert report_v3.validation_scope["uncertainty_validation_status"] == "HIERARCHICAL_BOOTSTRAP_T10"
    assert report_v3.validation_scope["scientific_acceptance"] is False
    assert "by_stratum" in report_v3.bootstrap_ci
    assert set(report_v3.bootstrap_ci["by_stratum"].keys()) == set(report_v3.strata.keys())
    assert "mean_total_s" not in report_v3.bootstrap_ci
    assert "legacy_pooled_block_bootstrap_mean_total_s" not in report_v3.bootstrap_ci

    strata_by_stage_rho = {
        (s["stratum_key"]["stage"], s["stratum_key"]["arrival_mode"], s["stratum_key"]["rho_target"]): s
        for s in report_v3.strata.values()
    }
    s_040 = strata_by_stage_rho[("E3", "POISSON_RHO", 0.4)]
    s_085 = strata_by_stage_rho[("E3", "POISSON_RHO", 0.85)]
    s_e4 = strata_by_stage_rho[("E4", "PERIODIC_POISSON", 0.6)]
    s_e1 = strata_by_stage_rho[("E1", "SEQUENTIAL", None)]

    # Check equal-run estimand field names on Q2
    for strat in (s_040, s_085, s_e4, s_e1):
        q2 = strat["queue_ladder"]["Q2"]
        assert "equal_run_mean_p50_wait_s" in q2
        assert "equal_run_mean_p95_wait_s" in q2
        assert "equal_run_mean_p99_wait_s" in q2
        assert "equal_run_mean_p50_total_s" in q2
        assert "equal_run_mean_p95_total_s" in q2
        assert "equal_run_mean_p99_total_s" in q2

    # E3 rho=0.40: non-tail cell -> p99 is NOT_TAIL_CELL; Q1-state is UNSUPPORTED_STATE_CONTRACT;
    # interior deadline_0.500000 is PASS (L < U), while boundary deadline_2.000000 has zero-width [0.0, 0.0] -> INCONCLUSIVE under D6-A2
    assert s_040["uncertainty"]["Q1-serial"]["metrics"]["p99_wait_s"]["label"] == "NOT_TAIL_CELL"
    assert s_040["uncertainty"]["Q1-serial"]["metrics"]["p99_total_s"]["label"] == "NOT_TAIL_CELL"
    assert s_040["adequacy"]["Q1-state"] == "UNSUPPORTED_STATE_CONTRACT"
    assert s_040["uncertainty"]["Q0"]["metrics"]["p95_wait_s"]["label"] == "NOT_APPLICABLE"
    assert s_040["uncertainty"]["Q0"]["metrics"]["p99_total_s"]["label"] == "NOT_APPLICABLE"
    assert s_040["adequacy"]["service"] == "ADEQUATE_IN_DECLARED_REGION"
    assert s_040["adequacy"]["Q0"] == "ADEQUATE_IN_DECLARED_REGION"
    assert s_040["adequacy"]["Q1-serial"] == "INCONCLUSIVE"
    dl_05 = s_040["uncertainty"]["Q1-serial"]["metrics"]["deadline_0.500000"]
    assert dl_05["label"] == "PASS"
    dl_20 = s_040["uncertainty"]["Q1-serial"]["metrics"]["deadline_2.000000"]
    assert dl_20["label"] == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in dl_20["reasons"]
    assert "BOUNDARY_PROBABILITY" not in dl_20["reasons"]
    assert "boundary_binomial_bound_95" not in dl_20

    # E3 rho=0.85: +35% bias -> FAIL -> NOT_ADEQUATE
    assert s_085["adequacy"]["service"] == "NOT_ADEQUATE"
    assert s_085["adequacy"]["Q1-serial"] == "NOT_ADEQUATE"

    # E4 tail cell: 3 x 10000 completions, is_tail_cell=True, wide between-run spread -> INCONCLUSIVE, Q0 NOT_APPLICABLE_ARRIVALS
    assert s_e4["uncertainty"]["Q1-serial"]["metrics"]["p99_total_s"]["is_tail_cell"] is True
    assert "INSUFFICIENT_TAIL_PRECISION" in s_e4["uncertainty"]["Q1-serial"]["metrics"]["p99_total_s"]["reasons"]
    assert "STRADDLES_THRESHOLD" in s_e4["uncertainty"]["Q1-serial"]["metrics"]["mean_total_s"]["reasons"]
    assert s_e4["adequacy"]["Q0"] == "NOT_APPLICABLE_ARRIVALS"
    assert s_e4["adequacy"]["Q1-serial"] == "INCONCLUSIVE"

    # E1 SEQUENTIAL: queue models NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL, service metrics labeled
    assert s_e1["adequacy"]["Q0"] == "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL"
    assert s_e1["adequacy"]["Q1-serial"] == "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL"
    assert s_e1["adequacy"]["Q1-state"] == "NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL"
    assert s_e1["adequacy"]["service"] == "ADEQUATE_IN_DECLARED_REGION"

    # Every reported interval carries n_clusters, n_usable, level, block_size, flags
    svc_m_int = s_040["uncertainty"]["service"]["metrics"]["service_mean"]["interval"]
    for req_key in ("n_clusters", "n_usable", "level", "block_size", "flags"):
        assert req_key in svc_m_int
    assert svc_m_int["n_clusters"] == 3
    assert "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED" in svc_m_int["flags"]

    # Leakage invariance in v3: mutating FINAL measured outcomes leaves Q0/Q1-serial/Q1-state predictions identical
    mutated_bundles = copy.deepcopy(final_bundles)
    for b in mutated_bundles:
        for rec in b["records"]:  # type: ignore[union-attr]
            rec["c_adm"] = 4
            rec["q_adm"] = 3
            rec["wait_s"] = float(rec["wait_s"]) * 2.5 + 1.0
            rec["service_s"] = float(rec["service_s"]) * 1.8
            rec["total_s"] = float(rec["wait_s"]) + float(rec["service_s"])
    report_v3_mut = evaluate_final(
        manifest_t10,
        mutated_bundles,
        expected_manifest_sha256=expected_sha_t10,
    )
    for strat_id, st_orig in report_v3.strata.items():
        st_mut = report_v3_mut.strata[strat_id]
        assert st_orig["queue_ladder"]["Q0"] == st_mut["queue_ladder"]["Q0"]
        assert st_orig["queue_ladder"]["Q1-serial"] == st_mut["queue_ladder"]["Q1-serial"]
        assert st_orig["queue_ladder"]["Q1-state"] == st_mut["queue_ladder"]["Q1-state"]
        assert st_orig["queue_ladder"]["Q2"]["mean_total_s"] != st_mut["queue_ladder"]["Q2"]["mean_total_s"]

    # Tables & figures renderer writes adequacy_cells.json and adequacy_cells.md with intervals and flags
    out_v3 = generate_reproducible_tables_and_figures(report_v3, tmp_path / "v3-out")
    assert out_v3["adequacy_cells_json"].is_file()
    assert out_v3["adequacy_cells_md"].is_file()
    md_text = out_v3["adequacy_cells_md"].read_text(encoding="utf-8")
    assert "FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED" in md_text
    assert "[" in md_text and "]" in md_text
    v3_eval_json = json.loads(out_v3["evaluation_report_json"].read_text(encoding="utf-8"))
    assert "bootstrap_ci" in v3_eval_json
    assert "by_stratum" in v3_eval_json["bootstrap_ci"]
    assert set(v3_eval_json["bootstrap_ci"]["by_stratum"].keys()) == set(report_v3.strata.keys())


def test_t10_coverage_oracle_mc_error_and_residual_pattern_gates() -> None:
    import analysis.main.service_model as sm
    from analysis.main.uncertainty import UncertaintyPolicy

    _, _, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds_t9.train_rows, contract)
    sel_report = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    base_svc = sel_report.winning_model
    s0_fit = sm.fit_s0(
        ds_t9.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )

    x_fixed = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    by_cadm: dict[int, tuple[float, float, float, float, float]] = {}
    for c_val in (1, 2):
        z_c = {"c_adm": c_val, "q_adm": 0}
        es_c, _ = sm.online_service_moments(base_svc, length_model, x_fixed, z_c, 32)
        sp_c, _ = sm.online_mixture_components(base_svc, length_model, x_fixed, z_c, 32)
        by_cadm[c_val] = (
            es_c,
            sm.distribution_quantile(sp_c[0], 0.10),
            sm.distribution_quantile(sp_c[0], 0.50),
            sm.distribution_quantile(sp_c[0], 0.90),
            sm.distribution_quantile(sp_c[0], 0.95),
        )
    pred_es = by_cadm[1][0]
    q10 = by_cadm[1][1]
    q90 = by_cadm[1][3]

    # Construct two adjacent E3 rho cells (rho=0.40 and rho=0.75) where:
    # - Within each stratum, adjacent c_adm in {1, 2} (n=1000 each >= 100) have >10% same-sign service bias on runs 1 & 2,
    #   while run 3 offsets so the primary service_mean interval is inside [-0.10, +0.10] (PASS),
    #   and D9 residual rule on c_adm flags service -> INCONCLUSIVE!
    # - Across adjacent rho=0.40 and rho=0.75, Q1-serial has >10% relative bias on mean_total_s across runs -> D9 flags Q1-serial.
    bundles: list[dict[str, object]] = []
    sched_map: dict[str, str] = {}
    for rho_val in (0.40, 0.75):
        for r_idx in range(3):
            run_id = f"res_e3_{int(rho_val * 100):03d}_r{r_idx + 1}"
            b, sha = _build_t10_synthetic_run_bundle(
                run_id=run_id,
                stage="E3",
                arrival_mode="POISSON_RHO",
                rho_target=rho_val,
                planned_rate_rps=1.05 / pred_es,
                n_records=2000,
                q1_pred=None,
                pred_service_mean_s=pred_es,
                pred_service_q10_s=q10,
                pred_service_q90_s=q90,
                rng_seed=900 + r_idx,
            )
            recs = list(b["records"])  # type: ignore[arg-type]
            for c_val, start_i, end_i in ((1, 0, 1000), (2, 1000, 2000)):
                es_c, _q10_c, q50_c, q90_c, q95_c = by_cadm[c_val]
                target_obs_mean = es_c * (1.15 if r_idx < 2 else 0.785)
                for idx in range(start_i, end_i):
                    rec = recs[idx]
                    rec["c_adm"] = c_val
                    mod = idx % 100
                    if mod < 81:
                        s_base = q50_c
                    elif mod < 91:
                        s_base = 0.5 * (q90_c + q95_c)
                    else:
                        s_base = q95_c * 1.15
                    rec["service_s"] = s_base
                    rec["wait_s"] = 0.0002 + 0.00001 * r_idx + 0.0001 * (idx % 5)
                    rec["total_s"] = float(rec["wait_s"]) + float(rec["service_s"])
                cur_sum_81_91 = sum(float(recs[i]["service_s"]) for i in range(start_i, end_i) if (i % 100) < 91)
                n_out = sum(1 for i in range(start_i, end_i) if (i % 100) >= 91)
                needed_out_val = max(q95_c * 1.05, (target_obs_mean * (end_i - start_i) - cur_sum_81_91) / n_out)
                for idx in range(start_i, end_i):
                    if (idx % 100) >= 91:
                        recs[idx]["service_s"] = needed_out_val
                        recs[idx]["total_s"] = float(recs[idx]["wait_s"]) + float(recs[idx]["service_s"])
            bundles.append(b)
            sched_map[run_id] = sha

    # Use tiny mc_replications=5 with canonical UncertaintyPolicy() (mc_error_fraction=0.10) to verify MC_ERROR_NOT_NEGLIGIBLE on Q1-serial
    q_policy = sm.QueuePolicy(
        mc_replications=5,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )
    u_policy = UncertaintyPolicy()
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=q_policy,
            uncertainty_policy=u_policy,
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest = freeze_models(
        {"length": length_model, "service": base_svc},
        sel_report,
        freeze_context=ctx,
    )
    report = evaluate_final(manifest, bundles, expected_manifest_sha256=str(manifest.manifest_sha256))

    for strat in report.strata.values():
        svc_ev = strat["service_evaluation"]
        assert svc_ev["equal_run_mean_coverage_80"] == pytest.approx(0.81, abs=1e-9)
        assert svc_ev["equal_run_mean_coverage_90"] == pytest.approx(0.91, abs=1e-9)
        # Residual pattern rule triggered on service (c_adm axis) and Q1-serial (rho axis)
        assert strat["uncertainty"]["residual_pattern"]["flagged"] is True
        assert strat["uncertainty"]["residual_pattern"]["by_model"]["service"]["flagged"] is True
        assert strat["uncertainty"]["residual_pattern"]["by_model"]["Q1-serial"]["flagged"] is True
        assert "STRUCTURED_RESIDUAL_PATTERN" in strat["uncertainty"]["residual_pattern"]["flags"]
        assert strat["adequacy"]["service"] == "INCONCLUSIVE"
        # Q0 deadline metrics are explicitly present as NOT_APPLICABLE
        assert strat["uncertainty"]["Q0"]["metrics"]["deadline_0.500000"]["label"] == "NOT_APPLICABLE"
        # Default tail_cells ("E3:0.75", "E3:0.92", "E4") matches E3 at rho=0.75 as is_tail_cell=True
        if strat["stratum_key"]["rho_target"] == 0.75:
            assert strat["uncertainty"]["is_tail_cell"] is True
            assert strat["uncertainty"]["Q1-serial"]["metrics"]["p99_total_s"]["label"] == "INCONCLUSIVE"
            assert "INSUFFICIENT_COMPLETIONS" in strat["uncertainty"]["Q1-serial"]["metrics"]["p99_total_s"]["reasons"]
        else:
            assert strat["uncertainty"]["is_tail_cell"] is False
            assert strat["uncertainty"]["Q1-serial"]["metrics"]["p99_total_s"]["label"] == "NOT_TAIL_CELL"
        # Inflated MC error relative to canonical mc_error_fraction=0.10 triggers MC_ERROR_NOT_NEGLIGIBLE on Q1-serial mean_wait_s
        q1_mw_reasons = strat["uncertainty"]["Q1-serial"]["metrics"]["mean_wait_s"]["reasons"]
        assert "MC_ERROR_NOT_NEGLIGIBLE" in q1_mw_reasons
        assert strat["uncertainty"]["Q1-serial"]["metrics"]["mean_wait_s"]["label"] == "INCONCLUSIVE"


def test_t10_d6_a1_end_to_end_zero_width_fail_and_boundary_probability_pass_and_short_run() -> None:
    """D6-A2 (P1) end-to-end: (a) zero-width outside tolerance -> FAIL / NOT_ADEQUATE; (b) boundary probability with 3x2000 (Codex counterexample) or 3x40 -> INCONCLUSIVE with DEGENERATE_UNCERTAINTY."""
    import analysis.main.service_model as sm

    _, _, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds_t9.train_rows, contract)
    sel_report = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    base_svc = sel_report.winning_model
    s0_fit = sm.fit_s0(
        ds_t9.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )

    x_fixed = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    z_fixed = {"c_adm": 1, "q_adm": 0}
    pred_es, _ = sm.online_service_moments(base_svc, length_model, x_fixed, z_fixed, 32)
    specs, _ = sm.online_mixture_components(base_svc, length_model, x_fixed, z_fixed, 32)
    q10_s = sm.distribution_quantile(specs[0], 0.10)
    q90_s = sm.distribution_quantile(specs[0], 0.90)

    bundles: list[dict[str, object]] = []
    sched_map: dict[str, str] = {}

    # Cell A (E3 rho=0.25): 3 runs x 2000 records with constant observed service_s = 1.5 * pred_es across all runs (zero-width outside [-0.10, +0.10])
    for r_idx in range(3):
        run_id = f"d6a_fail_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E3",
            arrival_mode="POISSON_RHO",
            rho_target=0.25,
            planned_rate_rps=0.25 / pred_es,
            n_records=2000,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            rng_seed=700,
        )
        for rec in b["records"]:  # type: ignore[union-attr]
            rec["service_s"] = 1.5 * pred_es
            rec["wait_s"] = 0.20
            rec["total_s"] = 0.20 + 1.5 * pred_es
        bundles.append(b)
        sched_map[run_id] = sha

    # Cell B-2000 (E3 rho=0.40): 3 runs x 2000 completions where all interior metrics PASS,
    # and boundary deadline_2.000000 met == 1.0 (0 misses observed & predicted: Codex counterexample) -> INCONCLUSIVE under D6-A2
    for r_idx, r_off in enumerate((-0.015, 0.0, 0.015)):
        run_id = f"d6b_2000_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E3",
            arrival_mode="POISSON_RHO",
            rho_target=0.40,
            planned_rate_rps=0.40 / pred_es,
            n_records=2000,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            run_offset_fraction=r_off,
            rng_seed=500 + r_idx,
        )
        bundles.append(b)
        sched_map[run_id] = sha

    # Cell B-short (E3 rho=0.60): 3 runs x 40 completions where observed & predicted deadline met == 1.0
    for r_idx, r_off in enumerate((-0.01, 0.0, 0.01)):
        run_id = f"d6b_short_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E3",
            arrival_mode="POISSON_RHO",
            rho_target=0.60,
            planned_rate_rps=0.20 / pred_es,
            n_records=40,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            run_offset_fraction=r_off,
            rng_seed=710 + r_idx,
        )
        bundles.append(b)
        sched_map[run_id] = sha

    q_policy = sm.QueuePolicy(
        mc_replications=80,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )
    import math

    import analysis.main.evaluate as ev
    from analysis.main.queue_models import q0_mg1, simulate_scenario_serial

    s0_model = s0_fit.s0_model
    assert s0_model is not None
    for b in bundles:
        run_id = str(b["run_id"])
        if run_id.startswith("d6b_2000_r"):
            sc = ev.build_queue_scenario(b, queue_policy=q_policy)
            es0, es2_0 = sm.online_service_moments(s0_model, length_model, x_fixed, z_fixed, 32)
            q0_res = q0_mg1(sc.planned_rate_rps or 1.0, es0, es2_0, arrival_mode=sc.arrival_mode, s0_supported=True)

            def _s0_samp(att, rng_i, _m=s0_model, _l=length_model):
                _, sd = sm.sample_online_service(
                    _m, _l, {"input_tokens": att.input_tokens, "task_class": att.task_class, "generation_mode": att.generation_mode}, {"c_adm": 1, "q_adm": 0}, att.output_max_tokens, rng_i
                )
                return float(sd)

            q1_res = simulate_scenario_serial(sc, _s0_samp, policy=q_policy, deadlines_s=(0.5, 1.0, 2.0)).to_payload()
            r_idx = int(run_id[-1]) - 1
            r_shift = (-0.015, 0.0, 0.015)[r_idx]
            w_mean_target = 0.5 * (float(q1_res["mean_wait_s"]) + float(q0_res.mean_wait_s or q1_res["mean_wait_s"])) * (1.0 + r_shift)
            w_p95_target = float(q1_res["p95_wait_s"]) * (1.0 + r_shift)
            raw_50 = [0.0] * 24 + [(-math.log(1.0 - (k - 24 + 0.5) / 26.0)) for k in range(24, 50)]
            scale_p95 = w_p95_target / (0.5 * (raw_50[47] + raw_50[48]))
            vals_50 = [v * scale_p95 for v in raw_50]
            diff_mean = w_mean_target - (sum(vals_50) / 50.0)
            for k in range(24, 45):
                vals_50[k] = max(0.0, vals_50[k] + diff_mean * (50.0 / 21.0))
            recs = list(b["records"])  # type: ignore[arg-type]
            for idx, rec in enumerate(recs):
                w_v = vals_50[idx % 50]
                rec["wait_s"] = w_v
                rec["total_s"] = w_v + float(rec["service_s"])
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=q_policy,
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest = freeze_models({"length": length_model, "service": base_svc}, sel_report, freeze_context=ctx)
    report = evaluate_final(manifest, bundles, expected_manifest_sha256=str(manifest.manifest_sha256))

    by_rho = {s["stratum_key"]["rho_target"]: s for s in report.strata.values()}
    # Cell A (rho=0.25): zero-width service_mean interval outside tolerance -> FAIL -> NOT_ADEQUATE
    svc_m_025 = by_rho[0.25]["uncertainty"]["service"]["metrics"]["service_mean"]
    assert svc_m_025["interval"]["degenerate"] is True
    assert svc_m_025["label"] == "FAIL"
    assert "DEGENERATE_UNCERTAINTY" in svc_m_025["reasons"]
    assert "INTERVAL_OUTSIDE_THRESHOLD" in svc_m_025["reasons"]
    assert by_rho[0.25]["adequacy"]["service"] == "NOT_ADEQUATE"

    # Cell B-2000 (rho=0.40, n=2000): boundary probability on deadline_2.000000 -> INCONCLUSIVE with DEGENERATE_UNCERTAINTY
    dl_2000 = by_rho[0.40]["uncertainty"]["Q1-serial"]["metrics"]["deadline_2.000000"]
    assert dl_2000["label"] == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in dl_2000["reasons"]
    assert "BOUNDARY_PROBABILITY" not in dl_2000["reasons"]
    assert "boundary_binomial_bound_95" not in dl_2000
    assert by_rho[0.40]["adequacy"]["Q1-serial"] == "INCONCLUSIVE"

    # Cell B-short (rho=0.60, n=40): boundary probability on deadline_2.000000 -> INCONCLUSIVE with DEGENERATE_UNCERTAINTY
    dl_short = by_rho[0.60]["uncertainty"]["Q1-serial"]["metrics"]["deadline_2.000000"]
    assert dl_short["label"] == "INCONCLUSIVE"
    assert "DEGENERATE_UNCERTAINTY" in dl_short["reasons"]
    assert "BOUNDARY_PROBABILITY" not in dl_short["reasons"]
    assert "boundary_binomial_bound_95" not in dl_short
    assert by_rho[0.60]["adequacy"]["Q1-serial"] == "INCONCLUSIVE"


def test_t10_d9_residual_pattern_decoupled_between_service_and_queue_models() -> None:
    """P1-3 (D9): Non-vacuous decoupling between queue rho-axis residual bias and service c_adm residual bias."""
    import math

    import analysis.main.evaluate as ev
    import analysis.main.service_model as sm
    from analysis.main.queue_models import q0_mg1, simulate_scenario_serial

    _, _, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds_t9.train_rows, contract)
    sel_report = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    base_svc = sel_report.winning_model
    s0_fit = sm.fit_s0(
        ds_t9.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    s0_model = s0_fit.s0_model
    assert s0_model is not None

    x_fixed = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    z_fixed = {"c_adm": 1, "q_adm": 0}
    pred_es, _ = sm.online_service_moments(base_svc, length_model, x_fixed, z_fixed, 32)
    specs, _ = sm.online_mixture_components(base_svc, length_model, x_fixed, z_fixed, 32)
    q10_s = sm.distribution_quantile(specs[0], 0.10)
    q90_s = sm.distribution_quantile(specs[0], 0.90)

    # Direction 1 (Non-vacuous queue D9):
    # Adjacent rho strata (0.25 and 0.40) with k=6 runs each where:
    # - All service metrics PASS -> service is ADEQUATE_IN_DECLARED_REGION.
    # - In runs 0 & 1 (2 >= 2 replicates), observed mean_wait_s is pred_w / 1.115 (so (pred_w - obs_w)/obs_w = +11.5% > 10% in both strata),
    #   while in runs 2..5 observed mean_wait_s is pred_w / (1.0 - r_shift), so the 95% hierarchical bootstrap interval on mean_wait_s
    #   and mean_total_s is strictly inside [-0.10, +0.10] (all primary metrics of Q0 and Q1-serial are PASS!).
    # - Therefore, D9 rho-axis flag ALONE downgrades Q0 and Q1-serial from ADEQUATE_IN_DECLARED_REGION to INCONCLUSIVE,
    #   without affecting service (which remains ADEQUATE_IN_DECLARED_REGION)!
    def _set_periodic_50_wait(recs: list[dict[str, object]], w_mean_target: float, w_p95_target: float, total_s_scale: float = 1.0) -> None:
        raw_50 = [0.0] * 24 + [(-math.log(1.0 - (k - 24 + 0.5) / 26.0)) for k in range(24, 50)]
        scale_p95 = w_p95_target / (0.5 * (raw_50[47] + raw_50[48]))
        vals_50 = [v * scale_p95 for v in raw_50]
        diff_mean = w_mean_target - (sum(vals_50) / 50.0)
        for k in range(24, 45):
            vals_50[k] = max(0.0, vals_50[k] + diff_mean * (50.0 / 21.0))
        for idx, rec in enumerate(recs):
            w_v = vals_50[idx % 50]
            rec["wait_s"] = w_v
            rec["total_s"] = w_v + float(rec["service_s"]) * total_s_scale

    prelim_d1: list[dict[str, object]] = []
    sched_d1: dict[str, str] = {}
    r_offs_d1 = (-0.015, -0.01, -0.005, 0.0, 0.005, 0.01, 0.015, 0.02)
    for rho_val in (0.35, 0.40):
        for r_idx, r_off in enumerate(r_offs_d1):
            run_id = f"d9_dir1_{int(rho_val * 100):03d}_r{r_idx + 1:02d}"
            b, sha = _build_t10_synthetic_run_bundle(
                run_id=run_id,
                stage="E3",
                arrival_mode="POISSON_RHO",
                rho_target=rho_val,
                planned_rate_rps=rho_val / pred_es,
                n_records=2000,
                q1_pred=None,
                pred_service_mean_s=pred_es,
                pred_service_q10_s=q10_s,
                pred_service_q90_s=q90_s,
                run_offset_fraction=r_off,
                rng_seed=810 + r_idx + int(rho_val * 100),
            )
            b["Deadlines"] = [0.5]
            prelim_d1.append(b)
            sched_d1[run_id] = sha

    q_pol_d1 = sm.QueuePolicy(mc_replications=80, base_seed=20261013, final_schedule_sha256_by_run=sched_d1)
    bundles_d1: list[dict[str, object]] = []
    for b in prelim_d1:
        run_id = str(b["run_id"])
        r_idx = int(run_id[-2:]) - 1
        r_off = r_offs_d1[r_idx]
        sc = ev.build_queue_scenario(b, queue_policy=q_pol_d1)
        es0, es2_0 = sm.online_service_moments(s0_model, length_model, x_fixed, z_fixed, 32)
        q0_res = q0_mg1(sc.planned_rate_rps or 1.0, es0, es2_0, arrival_mode=sc.arrival_mode, s0_supported=True)

        def _s0_samp(att, rng_i, _m=s0_model, _l=length_model):
            _, sd = sm.sample_online_service(
                _m, _l, {"input_tokens": att.input_tokens, "task_class": att.task_class, "generation_mode": att.generation_mode}, {"c_adm": 1, "q_adm": 0}, att.output_max_tokens, rng_i
            )
            return float(sd)

        q1_res = simulate_scenario_serial(sc, _s0_samp, policy=q_pol_d1, deadlines_s=(0.5,)).to_payload()
        q1_mw = float(q1_res["mean_wait_s"])
        q0_mw = float(q0_res.mean_wait_s or q1_mw)
        ref_mw = min(q1_mw, q0_mw)
        mid_mw = 0.5 * (q1_mw + q0_mw)
        # Runs 0 & 1: obs_w = ref_mw / 1.11 so both Q0 and Q1-serial have (pred_w - obs_w)/obs_w >= +0.11 > 0.10 (and obs_w >= 0.05s)
        # Runs 2..7: obs_w close to 1.06 * mid_mw so cell equal-run mean error interval stays strictly inside [-0.10, +0.10] (PASS!)
        if r_idx < 2:
            w_mean_target = ref_mw / 1.11
        else:
            w_mean_target = mid_mw * (1.06 + 0.002 * (r_idx - 2))
        w_p95_target = float(q1_res["p95_wait_s"]) * (1.0 + r_off)
        _set_periodic_50_wait(list(b["records"]), w_mean_target, w_p95_target)  # type: ignore[arg-type]
        bundles_d1.append(b)

    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx_d1 = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5,),
            queue_policy=q_pol_d1,
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest_d1 = freeze_models({"length": length_model, "service": base_svc}, sel_report, freeze_context=ctx_d1)
    rep_d1 = evaluate_final(manifest_d1, bundles_d1, expected_manifest_sha256=str(manifest_d1.manifest_sha256))
    for strat in rep_d1.strata.values():
        # Verify all primary metrics of Q0 and Q1-serial are PASS (non-vacuous!)
        q0_m = strat["uncertainty"]["Q0"]["metrics"]
        assert q0_m["mean_wait_s"]["label"] == "PASS"
        assert q0_m["mean_total_s"]["label"] == "PASS"
        q1_m = strat["uncertainty"]["Q1-serial"]["metrics"]
        for mk in ("mean_wait_s", "p95_wait_s", "mean_total_s", "p95_total_s", "deadline_0.500000"):
            assert q1_m[mk]["label"] == "PASS", f"{mk} was {q1_m[mk]}"
        # D9 rho-axis flag ALONE downgrades Q0 and Q1-serial to INCONCLUSIVE, while service stays ADEQUATE_IN_DECLARED_REGION
        assert strat["uncertainty"]["residual_pattern"]["by_model"]["Q0"]["flagged"] is True
        assert strat["uncertainty"]["residual_pattern"]["by_model"]["Q1-serial"]["flagged"] is True
        assert strat["uncertainty"]["residual_pattern"]["by_model"]["service"]["flagged"] is False
        assert strat["adequacy"]["Q0"] == "INCONCLUSIVE"
        assert strat["adequacy"]["Q1-serial"] == "INCONCLUSIVE"
        assert strat["adequacy"]["service"] == "ADEQUATE_IN_DECLARED_REGION"

    # Direction 2 (Non-vacuous service D9):
    # Single stratum (E3 rho=0.40, k=3 runs) where:
    # - 150 records at c_adm=1 and 150 records at c_adm=2 have -13% service bias ((pred - obs)/obs < -0.10, n=150 >= 100) across runs,
    #   while 1700 records at c_adm=3 have slight positive offset so overall service_mean, coverage_80, and coverage_90 all PASS!
    # - Q1-serial has all primary metrics PASS and no rho-axis residual pattern -> Q1-serial is ADEQUATE_IN_DECLARED_REGION,
    #   while service is downgraded by D9 c_adm flag ALONE from ADEQUATE_IN_DECLARED_REGION to INCONCLUSIVE!
    by_cadm: dict[int, tuple[float, float, float, float, float]] = {}
    for c_val in (1, 2, 3):
        z_c = {"c_adm": c_val, "q_adm": 0}
        es_c, _ = sm.online_service_moments(base_svc, length_model, x_fixed, z_c, 32)
        sp_c, _ = sm.online_mixture_components(base_svc, length_model, x_fixed, z_c, 32)
        by_cadm[c_val] = (
            es_c,
            sm.distribution_quantile(sp_c[0], 0.10),
            sm.distribution_quantile(sp_c[0], 0.50),
            sm.distribution_quantile(sp_c[0], 0.90),
            sm.distribution_quantile(sp_c[0], 0.95),
        )

    prelim_d2: list[dict[str, object]] = []
    sched_d2: dict[str, str] = {}
    for r_idx in range(3):
        run_id = f"d9_dir2_040_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E3",
            arrival_mode="POISSON_RHO",
            rho_target=0.40,
            planned_rate_rps=0.40 / pred_es,
            n_records=2000,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            rng_seed=820 + r_idx,
        )
        b["Deadlines"] = [0.5]
        prelim_d2.append(b)
        sched_d2[run_id] = sha

    q_pol_d2 = sm.QueuePolicy(mc_replications=80, base_seed=20261013, final_schedule_sha256_by_run=sched_d2)
    bundles_d2: list[dict[str, object]] = []
    for r_idx, b in enumerate(prelim_d2):
        sc = ev.build_queue_scenario(b, queue_policy=q_pol_d2)
        es0, es2_0 = sm.online_service_moments(s0_model, length_model, x_fixed, z_fixed, 32)
        q0_res = q0_mg1(sc.planned_rate_rps or 1.0, es0, es2_0, arrival_mode=sc.arrival_mode, s0_supported=True)

        def _s0_samp(att, rng_i, _m=s0_model, _l=length_model):
            _, sd = sm.sample_online_service(
                _m, _l, {"input_tokens": att.input_tokens, "task_class": att.task_class, "generation_mode": att.generation_mode}, {"c_adm": 1, "q_adm": 0}, att.output_max_tokens, rng_i
            )
            return float(sd)

        q1_res = simulate_scenario_serial(sc, _s0_samp, policy=q_pol_d2, deadlines_s=(0.5,)).to_payload()
        r_shift = (-0.025, 0.0, 0.025)[r_idx]
        w_mean_target = 0.5 * (float(q1_res["mean_wait_s"]) + float(q0_res.mean_wait_s or q1_res["mean_wait_s"]))
        w_p95_target = float(q1_res["p95_wait_s"])
        recs = list(b["records"])  # type: ignore[arg-type]
        n_r = len(recs)
        cov80_cut = (80, 81, 82)[r_idx]
        cov90_cut = (89, 90, 91)[r_idx]
        for c_val, start_i, end_i, mult in (
            (1, 0, 150, 1.15),
            (2, 150, 300, 1.15),
            (3, 300, 2000, (0.96, 0.975, 0.99)[r_idx]),
        ):
            es_c, _q10_c, q50_c, q90_c, q95_c = by_cadm[c_val]
            target_obs_mean = es_c * mult
            for idx in range(start_i, end_i):
                rec = recs[idx]
                rec["c_adm"] = c_val
                mod = idx % 100
                if mod < cov80_cut:
                    s_base = q50_c
                elif mod < cov90_cut:
                    s_base = 0.5 * (q90_c + q95_c)
                else:
                    s_base = q95_c * 1.15
                rec["service_s"] = s_base
            cur_sum_in = sum(float(recs[i]["service_s"]) for i in range(start_i, end_i) if (i % 100) < cov90_cut)
            n_out = sum(1 for i in range(start_i, end_i) if (i % 100) >= cov90_cut)
            needed_out_val = max(q95_c * 1.05, (target_obs_mean * (end_i - start_i) - cur_sum_in) / n_out)
            for idx in range(start_i, end_i):
                if (idx % 100) >= cov90_cut:
                    recs[idx]["service_s"] = needed_out_val
        # Align total_s and wait_s with Q1-serial predictions while keeping service_s intact
        obs_s_mean = sum(float(r["service_s"]) for r in recs) / n_r
        q1_mt = float(q1_res["mean_total_s"])
        _set_periodic_50_wait(
            recs,
            w_mean_target * (1.0 + 0.5 * r_shift),
            w_p95_target * (1.0 + 0.5 * r_shift),
            total_s_scale=(q1_mt - w_mean_target) / max(1e-6, obs_s_mean),
        )
        bundles_d2.append(b)

    ctx_d2 = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5,),
            queue_policy=q_pol_d2,
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest_d2 = freeze_models({"length": length_model, "service": base_svc}, sel_report, freeze_context=ctx_d2)
    rep_d2 = evaluate_final(manifest_d2, bundles_d2, expected_manifest_sha256=str(manifest_d2.manifest_sha256))
    strat_d2 = next(iter(rep_d2.strata.values()))
    svc_m_d2 = strat_d2["uncertainty"]["service"]["metrics"]
    assert svc_m_d2["service_mean"]["label"] == "PASS"
    assert svc_m_d2["coverage_80"]["label"] == "PASS"
    assert svc_m_d2["coverage_90"]["label"] == "PASS"
    assert strat_d2["uncertainty"]["Q1-serial"]["metrics"]["deadline_0.500000"]["interval"]["degenerate"] is False
    assert strat_d2["uncertainty"]["Q1-serial"]["metrics"]["deadline_0.500000"]["label"] == "PASS"
    assert strat_d2["uncertainty"]["residual_pattern"]["by_model"]["service"]["flagged"] is True
    assert strat_d2["uncertainty"]["residual_pattern"]["by_model"]["Q1-serial"]["flagged"] is False
    assert strat_d2["adequacy"]["service"] == "INCONCLUSIVE"
    assert strat_d2["adequacy"]["Q1-serial"] == "ADEQUATE_IN_DECLARED_REGION"


def test_t10_within_run_unresolved_records_arrival_order_and_censoring() -> None:
    """P2-3: completed=False records interleaved in arrival order are retained in RunBlocks and drive CENSORED_MEAN / CENSORED_TAIL; duplicate/empty runs rejected."""
    import analysis.main.service_model as sm
    from analysis.main.uncertainty import build_run_blocks

    _, _, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds_t9.train_rows, contract)
    sel_report = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    base_svc = sel_report.winning_model
    s0_fit = sm.fit_s0(
        ds_t9.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )

    x_fixed = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    z_fixed = {"c_adm": 1, "q_adm": 0}
    pred_es, _ = sm.online_service_moments(base_svc, length_model, x_fixed, z_fixed, 32)
    specs, _ = sm.online_mixture_components(base_svc, length_model, x_fixed, z_fixed, 32)
    q10_s = sm.distribution_quantile(specs[0], 0.10)
    q90_s = sm.distribution_quantile(specs[0], 0.90)

    bundles: list[dict[str, object]] = []
    sched_map: dict[str, str] = {}
    # E3 rho=0.75 tail cell: 3 runs of 10,150 total attempts where run 2 has 150 interleaved completed=False attempts (~1.4778% unresolved)
    for r_idx, r_off in enumerate((-0.01, 0.0, 0.01)):
        run_id = f"cens_e3_075_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E3",
            arrival_mode="POISSON_RHO",
            rho_target=0.75,
            planned_rate_rps=0.75 / pred_es,
            n_records=10150,
            unresolved_count=150 if r_idx == 1 else 0,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            run_offset_fraction=r_off,
            rng_seed=950 + r_idx,
        )
        if r_idx == 1:
            # Interleave the 150 completed=False records across arrival order instead of only at the end
            recs = list(b["records"])  # type: ignore[arg-type]
            for i, rec in enumerate(recs):
                rec["completed"] = not (i % 67 == 0 and (i // 67) < 150)
        bundles.append(b)
        sched_map[run_id] = sha

    rb_check = build_run_blocks(
        "cens_e3_075_r2",
        ("main7b", "E3", "POISSON_RHO", "FIXED_LENGTH", "rho0.75"),
        range(len(bundles[1]["records"])),  # type: ignore[arg-type]
        block_size=100,
    )
    flattened_indices = [idx for blk in rb_check.blocks for idx in blk]
    assert flattened_indices == list(range(10150))

    q_policy = sm.QueuePolicy(mc_replications=25, base_seed=20261013, final_schedule_sha256_by_run=sched_map)
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=q_policy,
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest = freeze_models({"length": length_model, "service": base_svc}, sel_report, freeze_context=ctx)
    report = evaluate_final(manifest, bundles, expected_manifest_sha256=str(manifest.manifest_sha256))
    strat = next(iter(report.strata.values()))
    q1_m = strat["uncertainty"]["Q1-serial"]["metrics"]
    assert "CENSORED_MEAN" in q1_m["mean_total_s"]["reasons"]
    assert "CENSORED_TAIL" in q1_m["p99_total_s"]["reasons"]
    assert "CENSORED_TAIL" not in q1_m["p95_total_s"]["reasons"]

    # Duplicate run_id in FINAL bundles raises ValueError
    with pytest.raises(ValueError, match="Duplicate run_id"):
        evaluate_final(
            manifest,
            [bundles[0], copy.deepcopy(bundles[0]), bundles[2]],
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )

    # Duplicate attempt_index in a FINAL bundle raises ValueError
    dup_att_bundles = copy.deepcopy(bundles)
    dup_att_bundles[0]["records"][1]["attempt_index"] = dup_att_bundles[0]["records"][0]["attempt_index"]  # type: ignore[index]
    with pytest.raises(ValueError, match="attempt_index"):
        evaluate_final(
            manifest,
            dup_att_bundles,
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )

    # Empty run bundle (0 records) raises ValueError
    empty_run_bundles = copy.deepcopy(bundles)
    empty_run_bundles[0]["records"] = []
    with pytest.raises(ValueError, match="Empty FINAL run bundle"):
        evaluate_final(
            manifest,
            empty_run_bundles,
            expected_manifest_sha256=str(manifest.manifest_sha256),
        )


def _build_t11_fast_v3_fixture(
    *,
    evidence_kind: str = "OFFLINE_SYNTHETIC",
    include_e3_tail: bool = True,
    include_e5_zero_shot: bool = False,
    explicit_metadata: bool = True,
) -> tuple[object, str, list[dict[str, object]], float, float, float]:
    import analysis.main.service_model as sm

    _, _, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds_t9.train_rows, contract)
    sel_report = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    base_svc = sel_report.winning_model
    s0_fit = sm.fit_s0(
        ds_t9.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )

    x_fixed = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    z_fixed = {"c_adm": 1, "q_adm": 0}
    pred_es, _ = sm.online_service_moments(base_svc, length_model, x_fixed, z_fixed, 32)
    specs, _ = sm.online_mixture_components(base_svc, length_model, x_fixed, z_fixed, 32)
    q10_s = sm.distribution_quantile(specs[0], 0.10)
    q90_s = sm.distribution_quantile(specs[0], 0.90)

    bundles: list[dict[str, object]] = []
    sched_map: dict[str, str] = {}

    for r_idx, r_off in enumerate((-0.01, 0.0, 0.01)):
        run_id = f"t11_e3_040_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E3",
            arrival_mode="POISSON_RHO",
            rho_target=0.40,
            planned_rate_rps=0.40 / pred_es,
            n_records=120,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            run_offset_fraction=r_off,
            rng_seed=810 + r_idx,
        )
        if explicit_metadata:
            b["model_id"] = "main7b"
            b["transfer_mode"] = "NOT_APPLICABLE"
        else:
            b.pop("model_id", None)
            b.pop("transfer_mode", None)
        bundles.append(b)
        sched_map[run_id] = sha

    if include_e3_tail:
        for r_idx, r_off in enumerate((-0.01, 0.0, 0.01)):
            run_id = f"t11_e3_075_r{r_idx + 1}"
            b, sha = _build_t10_synthetic_run_bundle(
                run_id=run_id,
                stage="E3",
                arrival_mode="POISSON_RHO",
                rho_target=0.75,
                planned_rate_rps=0.75 / pred_es,
                n_records=120,
                q1_pred=None,
                pred_service_mean_s=pred_es,
                pred_service_q10_s=q10_s,
                pred_service_q90_s=q90_s,
                run_offset_fraction=r_off,
                rng_seed=820 + r_idx,
            )
            if explicit_metadata:
                b["model_id"] = "main7b"
                b["transfer_mode"] = "NOT_APPLICABLE"
            else:
                b.pop("model_id", None)
                b.pop("transfer_mode", None)
            bundles.append(b)
            sched_map[run_id] = sha

    if include_e5_zero_shot:
        for r_idx, r_off in enumerate((-0.01, 0.0, 0.01)):
            run_id = f"t11_e5_zs_r{r_idx + 1}"
            b, sha = _build_t10_synthetic_run_bundle(
                run_id=run_id,
                stage="E5",
                arrival_mode="POISSON_RHO",
                rho_target=0.40,
                planned_rate_rps=0.40 / pred_es,
                n_records=120,
                q1_pred=None,
                pred_service_mean_s=pred_es,
                pred_service_q10_s=q10_s,
                pred_service_q90_s=q90_s,
                run_offset_fraction=r_off,
                rng_seed=830 + r_idx,
            )
            b["model_id"] = "external3b"
            if explicit_metadata:
                b["transfer_mode"] = "ZERO_SHOT"
            else:
                b.pop("transfer_mode", None)
            bundles.append(b)
            sched_map[run_id] = sha

    q_policy = sm.QueuePolicy(
        mc_replications=25,
        base_seed=20261013,
        final_schedule_sha256_by_run=sched_map,
    )
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": evidence_kind,
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=q_policy,
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest = freeze_models({"length": length_model, "service": base_svc}, sel_report, freeze_context=ctx)
    return manifest, str(manifest.manifest_sha256), bundles, pred_es, q10_s, q90_s


def test_t11_ce1_strict_reproduction_trust_anchor_and_no_overwrite(tmp_path: Path) -> None:
    """CE-T11-1: Strict reproduction requires an external trust anchor, v3 schema, non-synthetic evidence, and explicit stratum metadata; existing output_dir raises FileExistsError."""
    import hashlib

    manifest_v3_emp, sha_v3_emp, bundles_emp, _, _, _ = _build_t11_fast_v3_fixture(
        evidence_kind="EMPIRICAL_GPU_VERIFIED",
        include_e3_tail=False,
        include_e5_zero_shot=True,
        explicit_metadata=True,
    )
    report_v3_emp = evaluate_final(manifest_v3_emp, bundles_emp, expected_manifest_sha256=sha_v3_emp)
    out_dir = tmp_path / "pkg-v3-emp"
    outputs = generate_reproducible_tables_and_figures(report_v3_emp, out_dir)
    assert outputs["evaluation_report_json"].is_file()
    assert outputs["remediation_v2_report_json"].is_file()
    assert outputs["package_manifest_json"].is_file()
    assert outputs["remediation_v2_sha256sums"].is_file()

    # (b) No-overwrite protection on generate_reproducible_tables_and_figures and reproduce_package_from_files
    sentinel = out_dir / "sentinel.txt"
    sentinel.write_text("do-not-overwrite", encoding="utf-8")
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        generate_reproducible_tables_and_figures(report_v3_emp, out_dir)
    assert sentinel.read_text(encoding="utf-8") == "do-not-overwrite"

    eval_report_path = outputs["evaluation_report_json"]
    trusted_report_sha = hashlib.sha256(eval_report_path.read_bytes()).hexdigest()
    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        reproduce_package_from_files(
            eval_report_path,
            out_dir,
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_report_sha256=trusted_report_sha,
            expected_manifest_sha256=sha_v3_emp,
        )
    assert sentinel.read_text(encoding="utf-8") == "do-not-overwrite"

    # (a.1) STRICT_VERIFIED_V3 without external report hash or anchor receipt fails closed
    no_anchor_dir = tmp_path / "strict-no-anchor"
    with pytest.raises(ManifestIntegrityError, match="expected_report_sha256|anchor"):
        reproduce_package_from_files(
            eval_report_path,
            no_anchor_dir,
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_manifest_sha256=sha_v3_emp,
        )
    assert not no_anchor_dir.exists()

    # (a.2) STRICT_VERIFIED_V3 on a v2 report fails closed
    manifest_t9, sha_t9, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    report_v2 = evaluate_final(manifest_t9, copy.deepcopy(list(ds_t9.final_bundles)), expected_manifest_sha256=sha_t9)
    out_v2 = generate_reproducible_tables_and_figures(report_v2, tmp_path / "pkg-v2")
    v2_report_sha = hashlib.sha256(out_v2["evaluation_report_json"].read_bytes()).hexdigest()
    with pytest.raises(ManifestIntegrityError, match="paper1-final-evaluation-report-v3"):
        reproduce_package_from_files(
            out_v2["evaluation_report_json"],
            tmp_path / "strict-from-v2",
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_report_sha256=v2_report_sha,
            expected_manifest_sha256=sha_t9,
        )

    # (a.3) STRICT_VERIFIED_V3 rejects OFFLINE_SYNTHETIC, missing, null, empty, or unrecognized evidence_kind on primary reports even when schema and hashes match
    manifest_synth, sha_synth, bundles_synth, _, _, _ = _build_t11_fast_v3_fixture(
        evidence_kind="OFFLINE_SYNTHETIC",
        include_e3_tail=False,
        explicit_metadata=True,
    )
    report_synth = evaluate_final(manifest_synth, bundles_synth, expected_manifest_sha256=sha_synth)
    out_synth = generate_reproducible_tables_and_figures(report_synth, tmp_path / "pkg-synth")
    synth_report_sha = hashlib.sha256(out_synth["evaluation_report_json"].read_bytes()).hexdigest()
    with pytest.raises(ManifestIntegrityError, match="OFFLINE_SYNTHETIC|SYNTHETIC_V3_DEMO"):
        reproduce_package_from_files(
            out_synth["evaluation_report_json"],
            tmp_path / "strict-from-synth",
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_report_sha256=synth_report_sha,
            expected_manifest_sha256=sha_synth,
        )

    for bad_idx, bad_ev_kind in enumerate(
        ("__MISSING__", None, "", "   ", "OFFLINE_FIXTURE", "UNRECOGNIZED_EVIDENCE", 123)
    ):
        bad_primary_dir = tmp_path / f"bad-primary-ev-{bad_idx}"
        bad_primary_dir.mkdir(parents=True, exist_ok=True)
        bad_primary_obj = json.loads(eval_report_path.read_text(encoding="utf-8"))
        if bad_ev_kind == "__MISSING__":
            bad_primary_obj["validation_scope"].pop("evidence_kind", None)
        else:
            bad_primary_obj["validation_scope"]["evidence_kind"] = bad_ev_kind
        bad_primary_core = {k: v for k, v in bad_primary_obj.items() if k != "report_content_sha256"}
        bad_primary_obj["report_content_sha256"] = hashlib.sha256(
            (json.dumps(bad_primary_core, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
        ).hexdigest()
        bad_primary_path = bad_primary_dir / "evaluation_report.json"
        bad_primary_bytes = (
            json.dumps(bad_primary_obj, indent=2, sort_keys=True, allow_nan=False) + "\n"
        ).encode("utf-8")
        bad_primary_path.write_bytes(bad_primary_bytes)
        bad_primary_sha = hashlib.sha256(bad_primary_bytes).hexdigest()
        (bad_primary_dir / "SHA256SUMS").write_text(
            f"{bad_primary_sha}  evaluation_report.json\n", encoding="utf-8"
        )
        out_bad_primary = tmp_path / f"strict-bad-primary-{bad_idx}"
        with pytest.raises(ManifestIntegrityError, match="evidence_kind"):
            reproduce_package_from_files(
                bad_primary_path,
                out_bad_primary,
                reproduction_mode="STRICT_VERIFIED_V3",
                expected_report_sha256=bad_primary_sha,
                expected_manifest_sha256=sha_v3_emp,
            )
        assert not out_bad_primary.exists()

    # Unanchored LEGACY_AUDIT render (promotable_to_main_result=False) cannot be laundered into STRICT_VERIFIED_V3
    repro_legacy_primary = reproduce_package_from_files(
        eval_report_path,
        tmp_path / "repro-legacy-primary",
        reproduction_mode="LEGACY_AUDIT",
    )
    legacy_primary_sha = hashlib.sha256(
        repro_legacy_primary["evaluation_report_json"].read_bytes()
    ).hexdigest()
    with pytest.raises(ManifestIntegrityError, match="non-promotable|legacy-audit"):
        reproduce_package_from_files(
            repro_legacy_primary["evaluation_report_json"],
            tmp_path / "strict-from-legacy-primary",
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_report_sha256=legacy_primary_sha,
            expected_manifest_sha256=sha_v3_emp,
        )

    # (a.4) STRICT_VERIFIED_V3 rejects defaulted/implicit model_id or transfer_mode
    manifest_imp, sha_imp, bundles_imp, _, _, _ = _build_t11_fast_v3_fixture(
        evidence_kind="EMPIRICAL_GPU_VERIFIED",
        include_e3_tail=False,
        include_e5_zero_shot=True,
        explicit_metadata=False,
    )
    report_imp = evaluate_final(manifest_imp, bundles_imp, expected_manifest_sha256=sha_imp)
    out_imp = generate_reproducible_tables_and_figures(report_imp, tmp_path / "pkg-imp")
    imp_report_sha = hashlib.sha256(out_imp["evaluation_report_json"].read_bytes()).hexdigest()
    with pytest.raises(ManifestIntegrityError, match="model_id_explicit|transfer_mode_explicit"):
        reproduce_package_from_files(
            out_imp["evaluation_report_json"],
            tmp_path / "strict-from-imp",
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_report_sha256=imp_report_sha,
            expected_manifest_sha256=sha_imp,
        )

    # Positive STRICT_VERIFIED_V3 reproduction via verified external anchor receipt
    anchor_receipt = tmp_path / "external-anchor-receipt.json"
    anchor_payload = {
        "schema_version": "paper1-evaluation-anchor-receipt-v1",
        "expected_report_sha256": trusted_report_sha,
        "expected_manifest_sha256": sha_v3_emp,
    }
    anchor_bytes = (json.dumps(anchor_payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    anchor_receipt.write_bytes(anchor_bytes)
    anchor_sha = hashlib.sha256(anchor_bytes).hexdigest()

    repro_strict = reproduce_package_from_files(
        eval_report_path,
        tmp_path / "repro-strict-ok",
        reproduction_mode="STRICT_VERIFIED_V3",
        anchor_receipt_path=anchor_receipt,
        expected_anchor_receipt_sha256=anchor_sha,
    )
    pkg_manifest = json.loads(repro_strict["package_manifest_json"].read_text(encoding="utf-8"))
    assert pkg_manifest["reproduction_mode"] == "STRICT_VERIFIED_V3"
    assert pkg_manifest["source_evaluation_report_sha256"] == trusted_report_sha
    assert pkg_manifest["rendered_evaluation_report_sha256"] != trusted_report_sha
    repro_eval = json.loads(repro_strict["evaluation_report_json"].read_text(encoding="utf-8"))
    assert repro_eval["validation_scope"]["provenance_mode"] == "REPRODUCED_FROM_TRUST_ANCHORED_V3_REPORT_JSON"
    assert repro_eval["validation_scope"]["manifest_verified"] is False
    assert repro_eval["validation_scope"]["scientific_acceptance"] is False


def test_t11_ce2_tampered_report_fields_and_recomputed_sha256sums_rejected(tmp_path: Path) -> None:
    """CE-T11-2: Tampering any field of evaluation_report.json (even when recomputing sibling SHA256SUMS) is rejected by reproduce_package_from_files."""
    import hashlib

    manifest_v3, sha_v3, bundles_v3, _, _, _ = _build_t11_fast_v3_fixture(
        evidence_kind="OFFLINE_SYNTHETIC",
        include_e3_tail=False,
    )
    report_v3 = evaluate_final(manifest_v3, bundles_v3, expected_manifest_sha256=sha_v3)
    out_dir = tmp_path / "pkg-orig"
    outputs = generate_reproducible_tables_and_figures(report_v3, out_dir)
    eval_path = outputs["evaluation_report_json"]
    trusted_sha = hashlib.sha256(eval_path.read_bytes()).hexdigest()

    # Case 1: Tamper winning_family AND recompute sibling SHA256SUMS; external expected_report_sha256 catches it
    tampered_dir_1 = tmp_path / "tampered-1"
    tampered_dir_1.mkdir()
    raw_1 = json.loads(eval_path.read_text(encoding="utf-8"))
    raw_1["winning_family"] = "weibull_q"
    tampered_eval_1 = tampered_dir_1 / "evaluation_report.json"
    tampered_bytes_1 = (json.dumps(raw_1, indent=2, sort_keys=True) + "\n").encode("utf-8")
    tampered_eval_1.write_bytes(tampered_bytes_1)
    tampered_sha_1 = hashlib.sha256(tampered_bytes_1).hexdigest()
    (tampered_dir_1 / "SHA256SUMS").write_text(f"{tampered_sha_1}  evaluation_report.json\n", encoding="utf-8")

    with pytest.raises(ManifestIntegrityError, match="SHA-256|mismatch"):
        reproduce_package_from_files(
            tampered_eval_1,
            tmp_path / "repro-tampered-1",
            reproduction_mode="SYNTHETIC_V3_DEMO",
            expected_report_sha256=trusted_sha,
            expected_manifest_sha256=sha_v3,
        )

    # Case 2: Tamper bootstrap_ci or service_evaluation while passing the tampered outer file hash,
    # without updating internal report_content_sha256 -> caught by canonical content hash check
    with pytest.raises(ManifestIntegrityError, match="report_content_sha256"):
        reproduce_package_from_files(
            tampered_eval_1,
            tmp_path / "repro-tampered-2",
            reproduction_mode="SYNTHETIC_V3_DEMO",
            expected_report_sha256=tampered_sha_1,
            expected_manifest_sha256=sha_v3,
        )


def test_t11_ce3_per_stratum_rq_rows_no_pooling_and_no_ci_averaging(tmp_path: Path) -> None:
    """CE-T11-3: E3-only dataset produces per-stratum single-estimand RQ1/RQ2 rows without CI averaging and marks RQ3, RQ4a, RQ4b as missing/pending without pooling E3 numbers or formatting None as 0.0."""
    manifest_v3, sha_v3, bundles_v3, _, _, _ = _build_t11_fast_v3_fixture(
        evidence_kind="OFFLINE_SYNTHETIC",
        include_e3_tail=True,
        include_e5_zero_shot=False,
    )
    report_v3 = evaluate_final(manifest_v3, bundles_v3, expected_manifest_sha256=sha_v3)
    rq_by_id: dict[str, list[dict[str, object]]] = {}
    for row in report_v3.rq_rows:
        rq_by_id.setdefault(str(row["rq_id"]), []).append(dict(row))

    assert set(rq_by_id.keys()) == {"RQ1", "RQ2", "RQ3", "RQ4a", "RQ4b"}

    # RQ1: 2 rows (one per E3 stratum), metric_name == service_mean paired with relative_error_service_mean
    assert len(rq_by_id["RQ1"]) == 2
    for r1 in rq_by_id["RQ1"]:
        sid = str(r1["stratum_id"])
        assert sid in report_v3.strata
        assert r1["metric_name"] == "service_mean"
        assert r1["metric_unit"] == "s"
        assert r1["error_estimand"] == "relative_error_service_mean"
        assert r1["error_unit"] == "relative_error"
        st_m = report_v3.strata[sid]["uncertainty"]["service"]["metrics"]["service_mean"]
        assert r1["error_interval"] == [st_m["interval"]["lower"], st_m["interval"]["upper"]]
        assert r1["n_clusters"] == 3
        assert "mean_online_crps_s" in r1["aux_metrics"]  # type: ignore[operator]

    # RQ2: 1 row for the E3 rho=0.75 tail stratum only
    assert len(rq_by_id["RQ2"]) == 1
    r2 = rq_by_id["RQ2"][0]
    # D-R2 (signed 2026-11-13): the workload is part of the stratum id
    assert r2["stratum_id"] == "main7b:E3:POISSON_RHO:FIXED_LENGTH:rho0.75:MIX1"
    assert r2["metric_name"] == "p99_total_s"
    assert r2["error_estimand"] == "relative_error_p99_total_s"

    # RQ3 (E4), RQ4a (E5 zero-shot), RQ4b (E5 calibrated): missing/pending, never pooled from E3
    for rq_key, expected_status in (
        ("RQ3", "MISSING_STAGE_E4"),
        ("RQ4a", "MISSING_STAGE_E5_ZERO_SHOT"),
        ("RQ4b", "PENDING_CALIBRATED_3B_EVIDENCE"),
    ):
        assert len(rq_by_id[rq_key]) == 1
        row_missing = rq_by_id[rq_key][0]
        assert row_missing["stratum_id"] is None
        assert row_missing["metric"] is None
        assert row_missing["error_interval"] is None
        assert row_missing["n_clusters"] == 0
        assert row_missing["n_usable"] == 0
        assert row_missing["metric_status"] == expected_status

    out_v3 = generate_reproducible_tables_and_figures(report_v3, tmp_path / "ce3-out")
    md_text = out_v3["rq_table_md"].read_text(encoding="utf-8")
    tex_text = out_v3["rq_table_tex"].read_text(encoding="utf-8")
    assert "MISSING_STAGE_E4" in md_text
    assert "MISSING_STAGE_E5_ZERO_SHOT" in md_text
    assert "PENDING_CALIBRATED_3B_EVIDENCE" in md_text
    assert "MISSING\\_STAGE\\_E4" in tex_text
    assert "PENDING\\_CALIBRATED\\_3B\\_EVIDENCE" in tex_text


def test_t11_ce4_calibrated_3b_provenance_guard_and_synthetic_demo_banner(tmp_path: Path) -> None:
    """CE-T11-4: (a) E5 CALIBRATED bundle under main7b manifest raises ManifestIntegrityError; (b) SYNTHETIC_V3_DEMO stamps synthetic banner and non-promotable provenance."""
    import hashlib

    import analysis.main.service_model as sm

    manifest_main, sha_main, bundles_main, pred_es, q10_s, q90_s = _build_t11_fast_v3_fixture(
        evidence_kind="OFFLINE_SYNTHETIC",
        include_e3_tail=False,
        include_e5_zero_shot=True,
    )

    # Non-E5 bundle claiming ZERO_SHOT raises ValueError
    bad_e3_bundles = copy.deepcopy(bundles_main)
    bad_e3_bundles[0]["transfer_mode"] = "ZERO_SHOT"
    with pytest.raises(ValueError, match="transfer_mode"):
        evaluate_final(manifest_main, bad_e3_bundles, expected_manifest_sha256=sha_main)

    # (a) E5 bundle claiming CALIBRATED under main7b manifest raises ManifestIntegrityError
    mislabeled_cal_bundles = copy.deepcopy(bundles_main)
    for b in mislabeled_cal_bundles:
        if b["stage"] == "E5":
            b["transfer_mode"] = "CALIBRATED"
    with pytest.raises(ManifestIntegrityError, match="EXTERNAL3B_DEV_ONLY_NO_E5_FINAL|CALIBRATED"):
        evaluate_final(manifest_main, mislabeled_cal_bundles, expected_manifest_sha256=sha_main)

    # Separate verified calibrated 3B report with EXTERNAL3B_DEV_ONLY_NO_E5_FINAL provenance
    _, _, ds_t9, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds_t9.train_rows, contract)
    sel_report = select_service_family(
        ds_t9.train_rows,
        ds_t9.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    s0_fit = sm.fit_s0(
        ds_t9.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    cal_bundles: list[dict[str, object]] = []
    cal_sched: dict[str, str] = {}
    for r_idx, r_off in enumerate((-0.01, 0.0, 0.01)):
        run_id = f"t11_e5_cal_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E5",
            arrival_mode="POISSON_RHO",
            rho_target=0.40,
            planned_rate_rps=0.40 / pred_es,
            n_records=120,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            run_offset_fraction=r_off,
            rng_seed=860 + r_idx,
        )
        b["model_id"] = "external3b"
        b["transfer_mode"] = "CALIBRATED"
        cal_bundles.append(b)
        cal_sched[run_id] = sha

    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx_3b = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(contract, contract),
        selection_provenance={
            "model_id": "external3b",
            "split_isolation": "EXTERNAL3B_DEV_ONLY_NO_E5_FINAL",
            "train_split_sha256": "c" * 64,
            "selection_split_sha256": "d" * 64,
            "train_run_ids": sorted({r["run_id"] for r in ds_t9.train_rows}),
            "selection_run_ids": sorted({r["run_id"] for r in ds_t9.selection_rows}),
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=sm.QueuePolicy(mc_replications=25, base_seed=20261013, final_schedule_sha256_by_run=cal_sched),
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    manifest_3b = freeze_models(
        {"length": length_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx_3b,
    )
    sha_3b = str(manifest_3b.manifest_sha256)
    report_3b = evaluate_final(manifest_3b, cal_bundles, expected_manifest_sha256=sha_3b)
    assert "external3b:E5:POISSON_RHO:FIXED_LENGTH:rho0.40:CALIBRATED" in report_3b.strata

    report_main = evaluate_final(manifest_main, bundles_main, expected_manifest_sha256=sha_main)
    out_main = generate_reproducible_tables_and_figures(report_main, tmp_path / "main-pkg")
    out_3b = generate_reproducible_tables_and_figures(report_3b, tmp_path / "cal3b-pkg")
    main_report_sha = hashlib.sha256(out_main["evaluation_report_json"].read_bytes()).hexdigest()
    cal_report_sha = hashlib.sha256(out_3b["evaluation_report_json"].read_bytes()).hexdigest()

    # (b) SYNTHETIC_V3_DEMO merges verified calibrated 3B report into RQ4b and stamps synthetic banner everywhere
    repro_demo = reproduce_package_from_files(
        out_main["evaluation_report_json"],
        tmp_path / "repro-synth-demo",
        reproduction_mode="SYNTHETIC_V3_DEMO",
        expected_report_sha256=main_report_sha,
        expected_manifest_sha256=sha_main,
        calibrated_evaluation_report_path=out_3b["evaluation_report_json"],
        expected_calibrated_report_sha256=cal_report_sha,
        expected_calibrated_manifest_sha256=sha_3b,
    )
    demo_eval = json.loads(repro_demo["evaluation_report_json"].read_text(encoding="utf-8"))
    assert demo_eval["validation_scope"]["evidence_kind"] == "OFFLINE_SYNTHETIC"
    assert demo_eval["validation_scope"]["provenance_mode"] == "SYNTHETIC_DEMONSTRATION_NOT_EMPIRICAL"
    assert demo_eval["validation_scope"]["promotable_to_main_result"] is False
    assert demo_eval["validation_scope"]["scientific_acceptance"] is False
    assert demo_eval["validation_scope"]["calibrated_source_evaluation_report_sha256"] == cal_report_sha

    demo_pkg_manifest = json.loads(repro_demo["package_manifest_json"].read_text(encoding="utf-8"))
    assert demo_pkg_manifest["calibrated_source_evaluation_report_sha256"] == cal_report_sha

    rq_rows_demo = {r["rq_id"]: r for r in demo_eval["rq_rows"]}
    assert rq_rows_demo["RQ4a"]["stratum_id"] == "external3b:E5:POISSON_RHO:FIXED_LENGTH:rho0.40"
    assert rq_rows_demo["RQ4b"]["stratum_id"] == "external3b:E5:POISSON_RHO:FIXED_LENGTH:rho0.40:CALIBRATED"
    assert rq_rows_demo["RQ4b"]["metric_status"] == "COMPUTED"

    for artifact_key in ("rq_table_md", "rq_table_tex", "queue_strata_md", "adequacy_cells_md", "latency_figure_svg"):
        text = repro_demo[artifact_key].read_text(encoding="utf-8")
        assert "SYNTHETIC_DEMONSTRATION_ONLY" in text

    # (c) STRICT_VERIFIED_V3 rejects OFFLINE_SYNTHETIC, missing, null, empty, or unrecognized evidence_kind on calibrated_evaluation_report_path
    emp_main_obj = json.loads(out_main["evaluation_report_json"].read_text(encoding="utf-8"))
    emp_main_obj["validation_scope"]["evidence_kind"] = "QUALIFIED_EMPIRICAL_CAPTURE"
    emp_main_core = {k: v for k, v in emp_main_obj.items() if k != "report_content_sha256"}
    emp_main_obj["report_content_sha256"] = hashlib.sha256(
        (json.dumps(emp_main_core, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    ).hexdigest()
    emp_main_dir = tmp_path / "emp-main-dir"
    emp_main_dir.mkdir(parents=True, exist_ok=True)
    emp_main_path = emp_main_dir / "evaluation_report.json"
    emp_main_bytes = (json.dumps(emp_main_obj, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    emp_main_path.write_bytes(emp_main_bytes)
    emp_main_sha = hashlib.sha256(emp_main_bytes).hexdigest()
    (emp_main_dir / "SHA256SUMS").write_text(f"{emp_main_sha}  evaluation_report.json\n", encoding="utf-8")

    with pytest.raises(ManifestIntegrityError, match="OFFLINE_SYNTHETIC calibrated_evaluation_report_path"):
        reproduce_package_from_files(
            emp_main_path,
            tmp_path / "reject-synth-cal-in-strict",
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_report_sha256=emp_main_sha,
            expected_manifest_sha256=sha_main,
            calibrated_evaluation_report_path=out_3b["evaluation_report_json"],
            expected_calibrated_report_sha256=cal_report_sha,
            expected_calibrated_manifest_sha256=sha_3b,
        )

    for bad_idx, bad_cal_ev_kind in enumerate(
        ("__MISSING__", None, "", "   ", "OFFLINE_FIXTURE", "UNRECOGNIZED_EVIDENCE", 123)
    ):
        bad_cal_dir = tmp_path / f"bad-cal-ev-{bad_idx}"
        bad_cal_dir.mkdir(parents=True, exist_ok=True)
        bad_cal_obj = json.loads(out_3b["evaluation_report_json"].read_text(encoding="utf-8"))
        if bad_cal_ev_kind == "__MISSING__":
            bad_cal_obj["validation_scope"].pop("evidence_kind", None)
        else:
            bad_cal_obj["validation_scope"]["evidence_kind"] = bad_cal_ev_kind
        bad_cal_core = {k: v for k, v in bad_cal_obj.items() if k != "report_content_sha256"}
        bad_cal_obj["report_content_sha256"] = hashlib.sha256(
            (json.dumps(bad_cal_core, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
        ).hexdigest()
        bad_cal_path = bad_cal_dir / "evaluation_report.json"
        bad_cal_bytes = (
            json.dumps(bad_cal_obj, indent=2, sort_keys=True, allow_nan=False) + "\n"
        ).encode("utf-8")
        bad_cal_path.write_bytes(bad_cal_bytes)
        bad_cal_sha = hashlib.sha256(bad_cal_bytes).hexdigest()
        (bad_cal_dir / "SHA256SUMS").write_text(
            f"{bad_cal_sha}  evaluation_report.json\n", encoding="utf-8"
        )
        out_bad_cal = tmp_path / f"reject-bad-cal-in-strict-{bad_idx}"
        with pytest.raises(
            ManifestIntegrityError,
            match="calibrated_evaluation_report_path.*evidence_kind",
        ):
            reproduce_package_from_files(
                emp_main_path,
                out_bad_cal,
                reproduction_mode="STRICT_VERIFIED_V3",
                expected_report_sha256=emp_main_sha,
                expected_manifest_sha256=sha_main,
                calibrated_evaluation_report_path=bad_cal_path,
                expected_calibrated_report_sha256=bad_cal_sha,
                expected_calibrated_manifest_sha256=sha_3b,
            )
        assert not out_bad_cal.exists()

    # Positive STRICT_VERIFIED_V3 check when calibrated report has recognized empirical evidence_kind
    emp_cal_dir = tmp_path / "emp-cal-dir"
    emp_cal_dir.mkdir(parents=True, exist_ok=True)
    emp_cal_obj = json.loads(out_3b["evaluation_report_json"].read_text(encoding="utf-8"))
    emp_cal_obj["validation_scope"]["evidence_kind"] = "QUALIFIED_EMPIRICAL_CAPTURE"
    emp_cal_core = {k: v for k, v in emp_cal_obj.items() if k != "report_content_sha256"}
    emp_cal_obj["report_content_sha256"] = hashlib.sha256(
        (json.dumps(emp_cal_core, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    ).hexdigest()
    emp_cal_path = emp_cal_dir / "evaluation_report.json"
    emp_cal_bytes = (json.dumps(emp_cal_obj, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    emp_cal_path.write_bytes(emp_cal_bytes)
    emp_cal_sha = hashlib.sha256(emp_cal_bytes).hexdigest()
    (emp_cal_dir / "SHA256SUMS").write_text(f"{emp_cal_sha}  evaluation_report.json\n", encoding="utf-8")

    # Calibrated report rendered via LEGACY_AUDIT (promotable_to_main_result=False) is rejected by STRICT_VERIFIED_V3
    repro_legacy_cal = reproduce_package_from_files(
        emp_cal_path,
        tmp_path / "repro-legacy-cal",
        reproduction_mode="LEGACY_AUDIT",
    )
    legacy_cal_sha = hashlib.sha256(
        repro_legacy_cal["evaluation_report_json"].read_bytes()
    ).hexdigest()
    with pytest.raises(
        ManifestIntegrityError,
        match=r"(non-promotable|legacy-audit).*calibrated_evaluation_report_path",
    ):
        reproduce_package_from_files(
            emp_main_path,
            tmp_path / "reject-legacy-cal-in-strict",
            reproduction_mode="STRICT_VERIFIED_V3",
            expected_report_sha256=emp_main_sha,
            expected_manifest_sha256=sha_main,
            calibrated_evaluation_report_path=repro_legacy_cal["evaluation_report_json"],
            expected_calibrated_report_sha256=legacy_cal_sha,
            expected_calibrated_manifest_sha256=sha_3b,
        )

    repro_strict_cal = reproduce_package_from_files(
        emp_main_path,
        tmp_path / "repro-strict-cal-ok",
        reproduction_mode="STRICT_VERIFIED_V3",
        expected_report_sha256=emp_main_sha,
        expected_manifest_sha256=sha_main,
        calibrated_evaluation_report_path=emp_cal_path,
        expected_calibrated_report_sha256=emp_cal_sha,
        expected_calibrated_manifest_sha256=sha_3b,
    )
    strict_cal_eval = json.loads(repro_strict_cal["evaluation_report_json"].read_text(encoding="utf-8"))
    assert strict_cal_eval["validation_scope"]["scientific_acceptance"] is False
    assert strict_cal_eval["validation_scope"]["calibrated_source_evaluation_report_sha256"] == emp_cal_sha
    rq_rows_strict = {r["rq_id"]: r for r in strict_cal_eval["rq_rows"]}
    assert rq_rows_strict["RQ4b"]["metric_status"] == "COMPUTED"



def test_t11_ce5_null_unsupported_formatting_escaping_and_residual_diagnostics(tmp_path: Path) -> None:
    """CE-T11-5: Null/unsupported metrics never format as 0.0, special characters are escaped in LaTeX/MD/SVG, and v3 residual_diagnostics.{json,md} cover all 4 deferred D9 axes."""
    import xml.etree.ElementTree as ET

    import analysis.main.evaluate as ev

    # Unit checks on formatting and escaping helpers
    assert ev._fmt_num_or_status(None, status="NO_STATIONARY_MEAN") == "NO_STATIONARY_MEAN"
    assert ev._fmt_num_or_status(0.125, fmt=".4f") == "0.1250"
    with pytest.raises(TypeError):
        ev._fmt_num_or_status(True)
    with pytest.raises(ValueError):
        ev._fmt_num_or_status(float("nan"))

    assert ev._fmt_interval_or_status(None, status="NO_INTERVAL") == "NO_INTERVAL"
    assert ev._fmt_interval_or_status([-0.05, 0.08], fmt=".3f") == "[-0.050, 0.080]"

    escaped_tex = ev._escape_latex_text("NO_STATIONARY_MEAN & 10% #1 $x_y^2 ~ {a}")
    assert r"NO\_STATIONARY\_MEAN" in escaped_tex
    assert r"\&" in escaped_tex and r"\%" in escaped_tex and r"\#" in escaped_tex

    escaped_md = ev._escape_markdown_cell("FLAG_A | FLAG_B\nline2 `code`")
    assert r"\|" in escaped_md and "\n" not in escaped_md

    manifest_v3, sha_v3, bundles_v3, _, _, _ = _build_t11_fast_v3_fixture(
        evidence_kind="OFFLINE_SYNTHETIC",
        include_e3_tail=False,
    )
    import analysis.main.service_model as sm

    # Diversify input_tokens (64, 128, 256), output_tokens bins ([1, 32], [33, 128], [129, 512], >512), and task_class across the 120 records and matching planned_schedule
    upd_sched_map: dict[str, str] = {}
    for b in bundles_v3:
        meas_sched = [
            s_row
            for s_row in b["planned_schedule"]  # type: ignore[union-attr]
            if str(s_row.get("phase", "MEASUREMENT")) == "MEASUREMENT"
        ]
        for idx, rec in enumerate(b["records"]):  # type: ignore[union-attr]
            if idx % 4 == 0:
                rec["input_tokens"] = 64
                rec["output_tokens"] = 16
                rec["task_class"] = "SHORT_QA"
            elif idx % 4 == 1:
                rec["input_tokens"] = 128
                rec["output_tokens"] = 64
                rec["task_class"] = "SYNTHETIC_RETRIEVAL"
            elif idx % 4 == 2:
                rec["input_tokens"] = 128
                rec["output_tokens"] = 256
                rec["task_class"] = "LONG_SUMMARY"
            else:
                rec["input_tokens"] = 256
                rec["output_tokens"] = 600
                rec["task_class"] = "CODE_PATCH"
            if idx < len(meas_sched):
                meas_sched[idx]["input_tokens"] = rec["input_tokens"]
                meas_sched[idx]["task_class"] = rec["task_class"]
        new_sha = ev.canonical_schedule_rows_sha256(b["planned_schedule"])  # type: ignore[arg-type]
        b["schedule_sha256"] = new_sha
        upd_sched_map[str(b["run_id"])] = new_sha

    upd_ctx = replace(
        manifest_v3.freeze_context,
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=sm.QueuePolicy(
                mc_replications=25,
                base_seed=20261013,
                final_schedule_sha256_by_run=upd_sched_map,
            ),
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
    )
    manifest_v3 = freeze_models(
        {"length": manifest_v3.length_model, "service": manifest_v3.service_model},
        manifest_v3.selection_report,
        freeze_context=upd_ctx,
    )
    sha_v3 = str(manifest_v3.manifest_sha256)

    report_v3 = evaluate_final(manifest_v3, bundles_v3, expected_manifest_sha256=sha_v3)
    # Inject special characters into a flag string on a copy of strata to verify MD/TeX/SVG escaping
    strat_id = next(iter(report_v3.strata.keys()))
    report_v3.strata[strat_id]["uncertainty"]["service"]["metrics"]["service_mean"]["reasons"].append(
        "SPECIAL_FLAG_10%_&_|_<tag>"
    )
    for row in report_v3.rq_rows:
        if row["stratum_id"] == strat_id:
            row["flags"].append("SPECIAL_FLAG_10%_&_|_<tag>")  # type: ignore[union-attr]

    out_dir = tmp_path / "ce5-out"
    outputs = generate_reproducible_tables_and_figures(report_v3, out_dir)
    assert outputs["residual_diagnostics_json"].is_file()
    assert outputs["residual_diagnostics_md"].is_file()

    res_diag = json.loads(outputs["residual_diagnostics_json"].read_text(encoding="utf-8"))
    assert res_diag["diagnostic_only"] is True
    strat_diag = res_diag["by_stratum"][strat_id]
    assert strat_diag["diagnostic_only"] is True
    assert [g["group_label"] for g in strat_diag["axes"]["input_tokens"]] == ["64", "128", "256"]
    assert [g["group_label"] for g in strat_diag["axes"]["output_tokens"]] == [
        "[1, 32]",
        "[33, 128]",
        "[129, 512]",
        ">512",
    ]
    assert [g["group_label"] for g in strat_diag["axes"]["arrival_order_window"]] == [
        "window_000",
        "window_001",
    ]

    # Verify SVG is valid XML and contains no unescaped '<tag>' or '&'
    svg_text = outputs["latency_figure_svg"].read_text(encoding="utf-8")
    ET.fromstring(svg_text)

    # Verify Q1-state unsupported wait time is rendered as status token, never 0.000000
    qs_md = outputs["queue_strata_md"].read_text(encoding="utf-8")
    assert "UNSUPPORTED_STATE_CONTRACT" in qs_md


def test_t11_ce6_documentation_legacy_plan_and_operator_handoff_sync() -> None:
    """CE-T11-6 (doc part): Verify README.md, 2026-10-13 plan, and OPERATOR_HANDOFF.md are synchronized with T0-T11 and preserve O01-O13."""
    import re

    project_root = Path(__file__).resolve().parents[2]
    readme_text = (project_root / "README.md").read_text(encoding="utf-8")
    legacy_plan_text = (
        project_root / "docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md"
    ).read_text(encoding="utf-8")
    handoff_text = (project_root / "environment/nvidia/OPERATOR_HANDOFF.md").read_text(
        encoding="utf-8"
    )

    # 1. README.md synchronization (§4.1, T11-D5)
    assert "Manuscript: not yet started." not in readme_text
    assert "next is T6 (assets/release/Docker)" not in readme_text
    assert "EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY" in readme_text
    assert "MODEL_CALIBRATION_UNESTABLISHED" in readme_text
    assert "G0 SAFE_BLOCKED" in readme_text
    assert "PENDING_GPU_CAPTURE" in readme_text
    assert "scientific_acceptance = False" in readme_text
    assert "t10-independent-review.md" in readme_text
    assert "t11-independent-review.md" in readme_text

    # 2. Legacy 2026-10-13 plan audit (§4.2, T11-D6)
    assert "Remediation Traceability Table" in legacy_plan_text
    for task_id in ("T0", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8", "T9", "T10", "T11"):
        assert f"| `{task_id}` |" in legacy_plan_text
    assert (
        "[REQUIRES_G2_OR_LIVE_GPU]" in legacy_plan_text
        or "[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]" in legacy_plan_text
    )

    # 3. OPERATOR_HANDOFF.md synchronization (§4.3, D8)
    step_pattern = re.compile(
        r"(<!--\s*t7-step:\s*(O\d{2})\s*-->\s*```(?:bash|sh)\n.*?\n```)",
        re.DOTALL,
    )
    matches = step_pattern.findall(handoff_text)
    assert [m[1] for m in matches] == [f"O{i:02d}" for i in range(1, 14)]
    assert "Post-Copy Offline CPU Evaluation & Table Reproduction Boundary (After O13)" in handoff_text
    assert "STRICT_VERIFIED_V3" in handoff_text
    assert "reproduce_package_from_files" in handoff_text


def test_t11_ce6_manuscript_math_digest_and_ntv_itmo_invariants() -> None:
    """CE-T11-6 (manuscript part): Verify manuscript/paper1_ru.tex mathematical alignment, campaign digest, RQ4a/RQ4b split, PendingGpuCapture guards, and NTV ITMO formatting invariants."""
    import re

    project_root = Path(__file__).resolve().parents[2]
    tex_path = project_root / "manuscript/paper1_ru.tex"
    tex = tex_path.read_text(encoding="utf-8")

    # (a) Exact locked campaign SHA-256 and absence of stale pre-remediation hash
    assert "8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21" in tex
    assert "8c19724fdb20" in tex
    assert "c14cff61c819" not in tex
    # (a2) The authoritative design is the v2 FULL_STUDY contract (186 runs, 492 000 completions);
    #      v1 (132 runs) is cited only as a historical audit profile.
    assert "b5f35cd14a9cc8f69865b2a5c14ce216015a3cdf522d3948670dcc410af490af" in tex
    assert r"\textbf{186} & \textbf{492\,000} & \textbf{541\,200}" in tex
    assert r"\textbf{132} & \textbf{336\,000}" not in tex

    # (b) \PendingGpuCapture guards all empirical NVIDIA cells in Table 2
    assert r"\newcommand{\PendingGpuCapture}[1]{\texttt{[PENDING\_GPU\_CAPTURE: #1]}}" in tex
    assert tex.count(r"\PendingGpuCapture{") >= 15

    # (c) RQ4a (ZERO_SHOT) and RQ4b (CALIBRATED) separated; RQ4b deferred (no 3B DEVELOPMENT split in v2)
    assert "RQ4a" in tex
    assert "RQ4b" in tex
    assert r"EXTERNAL3B\_DEV\_ONLY\_NO\_E5\_FINAL" in tex
    assert r"PENDING\_CALIBRATED\_3B\_EVIDENCE" in tex

    # (d) Family-specific likelihood estimation (methodology revision 2026-11-01): pooled lognormal
    #     sigma, gamma shape likelihood equation, Weibull AFT; the legacy lognormal-derived
    #     reference-link mapping is gone. Prose stays abbreviation-free (no "MLE").
    assert r"\label{eq:sigma_pooled}" in tex
    assert r"\ln k - \psi(k)" in tex
    assert "ускоренного времени отказа" in tex
    assert r"\hat{\sigma}_{\text{fixed}} + \hat{\sigma}_{\text{natural}}" not in tex
    assert r"\mu_{\text{ref}} = m \exp(\sigma^2 / 2)" not in tex
    assert "MLE" not in tex

    # (d2) CAP-CAL construct validity: lambda_cap measured on MIX1 / NATURAL_EOS
    assert r"\texttt{CAP-CAL}" in tex and r"\texttt{DEADLINE-CAL}" in tex

    # (e) T9 & T10 status tokens and gate honesty
    for token in (
        r"STATIONARY\_MEAN",
        r"NO\_STATIONARY\_MEAN",
        r"UNSUPPORTED\_S0",
        r"NOT\_APPLICABLE\_ARRIVALS",
        r"NOT\_APPLICABLE\_CLOSED\_OR\_SEQUENTIAL",
        r"UNSUPPORTED\_STATE\_CONTRACT",
        r"FEW\_CLUSTERS\_COVERAGE\_NOT\_GUARANTEED",
        r"DEGENERATE\_UNCERTAINTY",
        r"G0 SAFE\_BLOCKED",
    ):
        assert token in tex, f"Missing token {token!r} in manuscript/paper1_ru.tex"

    # (f) NTV ITMO formatting invariants: УДК 004.942, 4-heading Аннотация, unnumbered \section*, bilingual Таблица/Table captions, (табл. 1)/(табл. 2), zero т.к./т.н.
    assert "УДК 004.942" in tex
    for heading in (
        r"\textbf{Введение.}",
        r"\textbf{Метод.}",
        r"\textbf{Основные результаты.}",
        r"\textbf{Обсуждение.}",
    ):
        assert heading in tex
    assert re.search(r"\\section\{", tex) is None
    assert re.search(r"\\subsection\{", tex) is None
    assert r"\section*{Введение}" in tex
    assert r"\section*{Обсуждение}" in tex
    assert r"\section*{Заключение}" in tex
    assert "Таблица 1." in tex and "Table 1." in tex
    assert "Таблица 2." in tex and "Table 2." in tex
    assert "(табл.~1)" in tex or "(табл. 1)" in tex
    assert "(табл.~2)" in tex or "(табл. 2)" in tex
    assert "см. табл." not in tex and "см. рис." not in tex
    assert "т.к." not in tex and "т. к." not in tex
    assert "т.н." not in tex and "т. н." not in tex
    assert "2406.12345" not in tex
    eng_abs_match = re.search(
        r"\\noindent\\textbf\{Abstract\.\}(.*?)\\noindent\\textbf\{Keywords:\}",
        tex,
        re.DOTALL,
    )
    assert eng_abs_match is not None
    eng_abs_clean = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", eng_abs_match.group(1))
    eng_abs_clean = re.sub(r"[\\{}~]", " ", eng_abs_clean)
    eng_abs_words = [w for w in eng_abs_clean.split() if w]
    assert 250 <= len(eng_abs_words) <= 400, f"English Abstract word count {len(eng_abs_words)} outside [250, 400]"
