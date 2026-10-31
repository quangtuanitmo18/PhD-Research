"""RED/GREEN tests for Remediation Task T1: schema lock, authorization, and evidence chain."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from paper1.nvidia_calibration import (
    CalibrationConfig,
    DeadlineCalibrationRun,
    ProbeObservation,
    SkeletonSchedule,
    capacity_search,
    freeze_rates_and_deadlines,
)
from paper1.nvidia_campaign import CampaignRunner
from paper1.nvidia_commands import campaign_main
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_evidence import (
    canonical_sha256,
    inspect_legacy_artifact_for_audit,
    resolve_campaign_dir,
    validate_approvals,
    validate_authorization,
    validate_campaign_id,
    verify_capacity_report,
    verify_evidence_digest,
    verify_qualification_report,
    verify_scenario_freeze,
)
from paper1.nvidia_qualification import make_overhead_fixture, run_qualification


def test_authorization_binds_scope_and_hash() -> None:
    p = {
        "manifest_sha256": "a" * 64,
        "run_scope": "campaign-a",
        "max_seconds": 60,
        "max_usd": 1.0,
    }
    with pytest.raises(ValueError):
        validate_authorization(p, manifest_sha256="b" * 64, run_scope="campaign-a")
    with pytest.raises(ValueError):
        validate_authorization(p, manifest_sha256="a" * 64, run_scope="campaign-b")


@pytest.mark.parametrize(
    ("bad_payload", "kwargs"),
    [
        ({"run_scope": "campaign-a", "max_seconds": 60, "max_usd": 1.0}, {}),
        ({"manifest_sha256": "a" * 64, "max_seconds": 60, "max_usd": 1.0}, {}),
        ({"manifest_sha256": "a" * 64, "run_scope": "campaign-a", "max_usd": 1.0}, {}),
        ({"manifest_sha256": "a" * 64, "run_scope": "campaign-a", "max_seconds": 60}, {}),
        (
            {
                "schema_version": "wrong-version",
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": 1.0,
            },
            {},
        ),
        (
            {
                "manifest_sha256": "A" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": 1.0,
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": True,
                "max_usd": 1.0,
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": True,
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": float("nan"),
                "max_usd": 1.0,
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": float("inf"),
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 0,
                "max_usd": 1.0,
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": -0.5,
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": 1.0,
                "shell_command": "echo nope",
            },
            {},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": 1.0,
                "expires_at_epoch_s": 1000.0,
            },
            {"now_epoch_s": 1000.0},
        ),
        (
            {
                "manifest_sha256": "a" * 64,
                "run_scope": "campaign-a",
                "max_seconds": 60,
                "max_usd": 1.0,
                "execution_id": "exec-replayed-01",
            },
            {"consumed_identities": {"exec-replayed-01"}},
        ),
    ],
)
def test_validate_authorization_rejects_malformed_inputs(
    bad_payload: dict[str, Any],
    kwargs: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):
        validate_authorization(
            bad_payload,
            manifest_sha256="a" * 64,
            run_scope="campaign-a",
            **kwargs,
        )


def test_canonical_sha256_rejects_nan_and_sorts_keys() -> None:
    d1 = canonical_sha256({"b": 1, "a": [2, 3]})
    d2 = canonical_sha256({"a": [2, 3], "b": 1})
    assert d1 == d2
    with pytest.raises(ValueError):
        canonical_sha256({"x": float("nan")})
    with pytest.raises(ValueError):
        canonical_sha256({"x": float("inf")})


def test_qualification_digest_changes_when_measurement_values_change() -> None:
    # R10: changing measurement latency/makespan while keeping status/counts identical MUST change evidence_sha256
    fix1 = make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00)
    fix2 = make_overhead_fixture(cb_ratio=1.02, ba_ratio=1.00)
    rep1 = run_qualification(fix1.config, fix1.backend)
    rep2 = run_qualification(fix2.config, fix2.backend)
    assert rep1.status == "QUALIFIED"
    assert rep2.status == "QUALIFIED"
    assert rep1.evidence_sha256 != rep2.evidence_sha256
    verify_qualification_report(rep1)
    with pytest.raises(ValueError, match="digest"):
        verify_qualification_report(replace(rep1, evidence_sha256=rep2.evidence_sha256))


def test_calibration_and_freeze_require_explicit_approval_and_recompute_upstream_digests() -> None:
    # Default operator_cost_approved must be False (cannot silently approve paid calibration or freeze)
    default_cfg = CalibrationConfig(model_id="main7b")
    assert default_cfg.operator_cost_approved is False

    class _BracketedProbe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    with pytest.raises(ValueError, match="operator_cost_approved"):
        capacity_search(_BracketedProbe(8.0), default_cfg)

    cap_7b = capacity_search(
        _BracketedProbe(8.0),
        CalibrationConfig(model_id="main7b", operator_cost_approved=True),
    )
    cap_3b = capacity_search(
        _BracketedProbe(16.0),
        CalibrationConfig(model_id="external3b", operator_cost_approved=True),
    )
    verify_capacity_report(cap_7b)

    # Tampering with lambda_cap_hat while keeping evidence_sha256 must fail upstream verification in freeze
    tampered_cap_7b = replace(cap_7b, lambda_cap_hat=99.0)
    with pytest.raises(ValueError, match="digest"):
        verify_capacity_report(tampered_cap_7b)

    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="1" * 64,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256="2" * 64,
    )
    skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )

    # Calling freeze_rates_and_deadlines without operator_cost_approved=True must fail
    with pytest.raises(ValueError, match="operator_cost_approved"):
        freeze_rates_and_deadlines(
            {"main7b": cap_7b, "external3b": cap_3b},
            {"main7b": dl_7b, "external3b": dl_3b},
            (skel,),
        )

    # Calling freeze_rates_and_deadlines with tampered upstream CapacityReport must fail
    with pytest.raises(ValueError, match="digest"):
        freeze_rates_and_deadlines(
            {"main7b": tampered_cap_7b, "external3b": cap_3b},
            {"main7b": dl_7b, "external3b": dl_3b},
            (skel,),
            operator_cost_approved=True,
        )

    frozen = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel,),
        operator_cost_approved=True,
    )
    verify_scenario_freeze(frozen)
    with pytest.raises(ValueError, match="digest"):
        verify_scenario_freeze(replace(frozen, capacities={"main7b": 99.0, "external3b": 16.0}))


def test_approvals_bind_manifest_and_campaign_and_legacy_artifacts_cannot_promote() -> None:
    valid_app = {
        "schema_version": "paper1-nvidia-approvals-v2",
        "campaign_id": "p1-nv-camp-01",
        "manifest_sha256": "c" * 64,
        "operator_cost_approved": True,
        "researcher_approval": "approved-by-researcher",
        "supervisor_approval": "approved-by-supervisor",
    }
    checked = validate_approvals(
        valid_app,
        manifest_sha256="c" * 64,
        campaign_id="p1-nv-camp-01",
    )
    assert checked["campaign_id"] == "p1-nv-camp-01"

    with pytest.raises(ValueError):
        validate_approvals(valid_app, manifest_sha256="d" * 64, campaign_id="p1-nv-camp-01")
    with pytest.raises(ValueError):
        validate_approvals(valid_app, manifest_sha256="c" * 64, campaign_id="p1-nv-camp-02")

    # Legacy v1 artifact is readable for audit only and cannot be promoted to v2 main schema
    legacy = {
        "schema_version": "paper1-nvidia-main-manifest-v1",
        "campaign_id": "p1-nv-legacy",
        "state": "MAIN_READY",
    }
    audit_view = inspect_legacy_artifact_for_audit(legacy)
    assert audit_view["audit_readable"] is True
    assert audit_view["promotable_to_main"] is False
    with pytest.raises(ValueError, match="schema_version"):
        verify_evidence_digest(legacy, expected_schema_version="paper1-nvidia-main-manifest-v2")


@pytest.mark.parametrize("bad_id", ["", "   ", "/abs/camp", "../escape", "a/b", "a\\b", "."])
def test_validate_campaign_id_rejects_traversal_and_absolute_paths(bad_id: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        validate_campaign_id(bad_id)
    with pytest.raises(ValueError):
        resolve_campaign_dir(tmp_path, bad_id)


def test_status_is_strictly_readonly_and_two_campaigns_in_same_root_do_not_collide(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from tests.test_nvidia_campaign import FakeBackend

    nonexistent_root = tmp_path / "readonly-root"
    rc = campaign_main(["status", "--campaign", "p1-nv-readonly", "--root", str(nonexistent_root)])
    assert rc == 0
    assert not nonexistent_root.exists()
    out = capsys.readouterr().out
    assert "p1-nv-readonly" in out

    # CampaignRunner must reject missing lambda_cap_by_model (no silent 10/16 default)
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:2]
    shared_root = tmp_path / "shared-campaigns"

    _qa, _ca, _fa, manifest_a, approvals_a = _build_valid_upstream_and_main_manifest(
        "p1-nv-camp-a"
    )
    _qb, _cb, _fb, manifest_b, approvals_b = _build_valid_upstream_and_main_manifest(
        "p1-nv-camp-b"
    )

    with pytest.raises(ValueError, match="lambda_cap_by_model"):
        CampaignRunner(
            campaign_id="p1-nv-camp-a",
            root_dir=shared_root,
            runs=runs[:1],
            backend=FakeBackend(),
            hardware_fingerprint={"gpu_uuid": "GPU-1", "image_digest": "sha256:" + "a" * 64, "source_sha256": "b" * 64},
            authorized_ceiling={
                "max_seconds": 3600,
                "max_usd": 50.0,
                "manifest_sha256": manifest_a["manifest_sha256"],
                "run_scope": "p1-nv-camp-a",
            },
            verified_manifest=manifest_a,
            verified_approvals=approvals_a,
            lambda_cap_by_model=None,
        )

    runner_a = CampaignRunner(
        campaign_id="p1-nv-camp-a",
        root_dir=shared_root,
        runs=runs[:1],
        backend=FakeBackend(),
        hardware_fingerprint={"gpu_uuid": "GPU-1", "image_digest": "sha256:" + "a" * 64, "source_sha256": "b" * 64},
        authorized_ceiling={
            "max_seconds": 3600,
            "max_usd": 50.0,
            "manifest_sha256": manifest_a["manifest_sha256"],
            "run_scope": "p1-nv-camp-a",
        },
        verified_manifest=manifest_a,
        verified_approvals=approvals_a,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
    )
    runner_b = CampaignRunner(
        campaign_id="p1-nv-camp-b",
        root_dir=shared_root,
        runs=runs[1:2],
        backend=FakeBackend(),
        hardware_fingerprint={"gpu_uuid": "GPU-1", "image_digest": "sha256:" + "a" * 64, "source_sha256": "b" * 64},
        authorized_ceiling={
            "max_seconds": 3600,
            "max_usd": 50.0,
            "manifest_sha256": manifest_b["manifest_sha256"],
            "run_scope": "p1-nv-camp-b",
        },
        verified_manifest=manifest_b,
        verified_approvals=approvals_b,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
    )
    runner_a.resume_collection()
    runner_b.resume_collection()

    assert runner_a.root_dir == shared_root / "p1-nv-camp-a"
    assert runner_b.root_dir == shared_root / "p1-nv-camp-b"
    assert (shared_root / "p1-nv-camp-a" / "manifest" / "campaign-ledger.json").is_file()
    assert (shared_root / "p1-nv-camp-b" / "manifest" / "campaign-ledger.json").is_file()


def test_build_main_manifest_and_advance_campaign_recompute_upstream_evidence() -> None:
    from paper1.nvidia_campaign import CampaignContext, CampaignState, advance_campaign
    from paper1.nvidia_evidence import build_main_manifest, validate_raw_file_inventory

    with pytest.raises(ValueError, match="unsafe"):
        validate_raw_file_inventory({"../escape.jsonl": "a" * 64})

    prov_src = "3" * 64
    prov_cfg = "4" * 64
    prov_rt = "5" * 64
    prov_inv = {"qualification/overhead.json": "6" * 64}

    fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=prov_inv,
    )
    qual_rep = run_qualification(fix.config, fix.backend)

    class _Probe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    cap_7b = capacity_search(
        _Probe(8.0),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=prov_inv,
        ),
    )
    cap_3b = capacity_search(
        _Probe(16.0),
        CalibrationConfig(
            model_id="external3b",
            operator_cost_approved=True,
            source_sha256=prov_src,
            config_sha256=prov_cfg,
            runtime_sha256=prov_rt,
            raw_file_inventory=prov_inv,
        ),
    )
    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="1" * 64,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256="2" * 64,
    )
    skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )
    freeze = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel,),
        operator_cost_approved=True,
    )
    manifest = build_main_manifest(
        campaign_id="p1-nv-chain-01",
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=freeze,
        source_sha256=prov_src,
        config_sha256=prov_cfg,
        runtime_sha256=prov_rt,
        raw_file_inventory=prov_inv,
        max_seconds=3600.0,
        max_usd=25.0,
    )
    assert manifest["schema_version"] == "paper1-nvidia-main-manifest-v2"
    manifest_sha = str(manifest["manifest_sha256"])

    # Tampering one byte in qualification_report measurements invalidates advance_campaign to MAIN_READY
    tampered_qual = replace(qual_rep, attempts_per_model=qual_rep.attempts_per_model + 1)
    bad_ctx = CampaignContext(
        campaign_id="p1-nv-chain-01",
        state=CampaignState.ESTIMATED,
        human_approvals_verified=True,
        qualification_report=tampered_qual,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=freeze,
        main_manifest=manifest,
        approvals_payload={
            "schema_version": "paper1-nvidia-approvals-v2",
            "campaign_id": "p1-nv-chain-01",
            "manifest_sha256": manifest_sha,
            "operator_cost_approved": True,
            "researcher_approval": "sig-r",
            "supervisor_approval": "sig-s",
        },
        manifest_sha256=manifest_sha,
    )
    with pytest.raises(ValueError, match="digest"):
        advance_campaign(bad_ctx)

    good_ctx = replace(bad_ctx, qualification_report=qual_rep)
    assert advance_campaign(good_ctx) is CampaignState.MAIN_READY


def test_p1_1_advance_campaign_rejects_missing_evidence_on_every_transition() -> None:
    from paper1.nvidia_campaign import CampaignContext, CampaignState, advance_campaign

    # Boolean flags alone without verified upstream evidence MUST be rejected on every transition
    for state in (
        CampaignState.PREPARED,
        CampaignState.PREFLIGHT_OK,
        CampaignState.QUALIFIED,
        CampaignState.ESTIMATED,
    ):
        ctx = CampaignContext(
            campaign_id="p1-nv-no-evidence",
            state=state,
            preflight_ok=True,
            qualified=True,
            estimated=True,
            human_approvals_verified=True,
        )
        with pytest.raises(ValueError):
            advance_campaign(ctx)


def test_p1_2_runner_rejects_missing_run_scope_and_self_compared_manifest_hash(
    tmp_path: Path,
) -> None:
    from tests.test_nvidia_campaign import FakeBackend

    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:1]
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        "p1-nv-scope-check"
    )

    # Missing run_scope in authorized_ceiling must be rejected (no silent auto-fill)
    with pytest.raises(ValueError, match="run_scope"):
        CampaignRunner(
            campaign_id="p1-nv-scope-check",
            root_dir=tmp_path / "campaigns",
            runs=runs,
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "max_seconds": 3600,
                "max_usd": 50.0,
                "manifest_sha256": main_manifest["manifest_sha256"],
            },
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )

    # Self-asserted manifest_sha256 without a matching independently verified manifest must be rejected
    with pytest.raises(ValueError, match="manifest"):
        CampaignRunner(
            campaign_id="p1-nv-scope-check",
            root_dir=tmp_path / "campaigns",
            runs=runs,
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "max_seconds": 3600,
                "max_usd": 50.0,
                "manifest_sha256": "c" * 64,
                "run_scope": "p1-nv-scope-check",
            },
            verified_approvals=approvals,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )

    # Mismatched manifest_sha256 vs verified_manifest must be rejected
    with pytest.raises(ValueError, match="manifest_sha256"):
        CampaignRunner(
            campaign_id="p1-nv-scope-check",
            root_dir=tmp_path / "campaigns",
            runs=runs,
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "max_seconds": 3600,
                "max_usd": 50.0,
                "manifest_sha256": "c" * 64,
                "run_scope": "p1-nv-scope-check",
            },
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )


def test_p1_3_expired_authorization_and_post_completion_replay_are_rejected_by_default(
    tmp_path: Path,
) -> None:
    from paper1.nvidia_campaign import CampaignState
    from tests.test_nvidia_campaign import FakeBackend

    # 1. expires_at_epoch_s=1 must be rejected even when caller does NOT pass now_epoch_s
    expired = {
        "manifest_sha256": "a" * 64,
        "run_scope": "campaign-a",
        "max_seconds": 60,
        "max_usd": 1.0,
        "expires_at_epoch_s": 1,
    }
    with pytest.raises(ValueError, match="expired"):
        validate_authorization(expired, manifest_sha256="a" * 64, run_scope="campaign-a")

    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:2]
    campaigns_root = tmp_path / "replay-campaigns"
    _qual_a, _caps_a, _freeze_a, manifest_a, approvals_a = _build_valid_upstream_and_main_manifest(
        "p1-nv-replay-a"
    )
    auth_a = {
        "manifest_sha256": manifest_a["manifest_sha256"],
        "run_scope": "p1-nv-replay-a",
        "max_seconds": 3600.0,
        "max_usd": 50.0,
        "execution_id": "exec-token-001",
    }

    # 2. Legitimate resume of an interrupted (PARTIAL) campaign with the same non-expired authorization is allowed
    backend_interrupted = FakeBackend(interrupt_on_run_id=runs[0].run_id)
    runner_partial = CampaignRunner(
        campaign_id="p1-nv-replay-a",
        root_dir=campaigns_root,
        runs=runs,
        backend=backend_interrupted,
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling=auth_a,
        verified_manifest=manifest_a,
        verified_approvals=approvals_a,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
    )
    assert runner_partial.resume_collection() is CampaignState.PARTIAL
    backend_interrupted.interrupt_on_run_id = None
    assert runner_partial.resume_collection() is CampaignState.PARTIAL

    # 3. Cross-campaign reuse of execution_id="exec-token-001" is rejected
    _qual_b, _caps_b, _freeze_b, manifest_b, approvals_b = _build_valid_upstream_and_main_manifest(
        "p1-nv-replay-b"
    )
    with pytest.raises(ValueError, match="replayed"):
        CampaignRunner(
            campaign_id="p1-nv-replay-b",
            root_dir=campaigns_root,
            runs=runs[:1],
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "manifest_sha256": manifest_b["manifest_sha256"],
                "run_scope": "p1-nv-replay-b",
                "max_seconds": 3600.0,
                "max_usd": 50.0,
                "execution_id": "exec-token-001",
            },
            verified_manifest=manifest_b,
            verified_approvals=approvals_b,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )

    # 4. Once a campaign reaches CAPTURE_COMPLETE, replaying the consumed authorization is rejected
    auth_b = {
        "manifest_sha256": manifest_b["manifest_sha256"],
        "run_scope": "p1-nv-replay-b",
        "max_seconds": 3600.0,
        "max_usd": 50.0,
        "execution_id": "exec-token-002",
    }
    runner_b = CampaignRunner(
        campaign_id="p1-nv-replay-b",
        root_dir=campaigns_root,
        runs=runs[:1],
        backend=FakeBackend(),
        hardware_fingerprint={
            "gpu_uuid": "GPU-1",
            "image_digest": "sha256:" + "a" * 64,
            "source_sha256": "b" * 64,
        },
        authorized_ceiling=auth_b,
        verified_manifest=manifest_b,
        verified_approvals=approvals_b,
        lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
    )
    assert runner_b.resume_collection() is CampaignState.CAPTURE_COMPLETE
    with pytest.raises(ValueError, match="replayed"):
        runner_b.resume_collection()
    with pytest.raises(ValueError, match="replayed"):
        CampaignRunner(
            campaign_id="p1-nv-replay-b",
            root_dir=campaigns_root,
            runs=runs[:1],
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling=auth_b,
            verified_manifest=manifest_b,
            verified_approvals=approvals_b,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )


def test_p1_4_build_main_manifest_rejects_empty_or_mismatched_upstream_provenance() -> None:
    from paper1.nvidia_evidence import build_main_manifest

    # Fixture qualification report has empty source_sha256="" by default -> must not promote to main manifest
    fix = make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00)
    qual_without_prov = run_qualification(fix.config, fix.backend)

    class _Probe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    cap_7b = capacity_search(
        _Probe(8.0),
        CalibrationConfig(model_id="main7b", operator_cost_approved=True),
    )
    cap_3b = capacity_search(
        _Probe(16.0),
        CalibrationConfig(model_id="external3b", operator_cost_approved=True),
    )
    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="1" * 64,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256="2" * 64,
    )
    skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )
    freeze = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel,),
        operator_cost_approved=True,
    )
    with pytest.raises(ValueError, match="provenance|source_sha256"):
        build_main_manifest(
            campaign_id="p1-nv-chain-01",
            qualification_report=qual_without_prov,
            capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
            scenario_freeze=freeze,
            source_sha256="3" * 64,
            config_sha256="4" * 64,
            runtime_sha256="5" * 64,
            raw_file_inventory={"qualification/overhead.json": "6" * 64},
            max_seconds=3600.0,
            max_usd=25.0,
        )

    # Also test mismatched source_sha256 between qualification report and main manifest
    fix_mismatched = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256="9" * 64,
        config_sha256="4" * 64,
        runtime_sha256="5" * 64,
        raw_file_inventory={"qualification/overhead.json": "6" * 64},
    )
    qual_mismatched = run_qualification(fix_mismatched.config, fix_mismatched.backend)
    with pytest.raises(ValueError, match="provenance mismatch on source_sha256"):
        build_main_manifest(
            campaign_id="p1-nv-chain-01",
            qualification_report=qual_mismatched,
            capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
            scenario_freeze=freeze,
            source_sha256="3" * 64,
            config_sha256="4" * 64,
            runtime_sha256="5" * 64,
            raw_file_inventory={"qualification/overhead.json": "6" * 64},
            max_seconds=3600.0,
            max_usd=25.0,
        )


def test_p2_5_status_and_verify_do_not_fall_back_to_other_campaign_ledger_at_root(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    root = tmp_path / "campaigns"
    (root / "manifest").mkdir(parents=True, exist_ok=True)
    (root / "manifest" / "campaign-ledger.json").write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-campaign-ledger-v1",
                "campaign_id": "campaign-a",
                "state": "CAPTURE_COMPLETE",
                "runs": {},
            }
        ),
        encoding="utf-8",
    )

    rc_status = campaign_main(["status", "--campaign", "campaign-b", "--root", str(root)])
    assert rc_status == 0
    out_payload = json.loads(capsys.readouterr().out)
    assert out_payload["campaign_id"] == "campaign-b"
    assert out_payload["state"] == "PREPARED"

    rc_verify = campaign_main(
        ["verify", "--campaign", "campaign-b", "--measurement-only", "--root", str(root)]
    )
    assert rc_verify != 0


def _build_valid_upstream_and_main_manifest(
    campaign_id: str,
    *,
    source_sha256: str = "b" * 64,
    config_sha256: str = "4" * 64,
    runtime_sha256: str = "5" * 64,
    main7b_cap: float = 9.5,
    external3b_cap: float = 15.5,
) -> tuple[Any, dict[str, Any], Any, dict[str, object], dict[str, object]]:
    from paper1.nvidia_evidence import build_main_manifest

    prov_inv = {"qualification/overhead.json": "6" * 64}
    fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256=source_sha256,
        config_sha256=config_sha256,
        runtime_sha256=runtime_sha256,
        raw_file_inventory=prov_inv,
    )
    qual_rep = run_qualification(fix.config, fix.backend)

    class _Probe:
        def __init__(self, r0: float) -> None:
            self._r0 = r0

        def measure_closed_loop_r0(self) -> float:
            return self._r0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= self._r0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    cap_7b = capacity_search(
        _Probe(main7b_cap / 1.25),
        CalibrationConfig(
            model_id="main7b",
            operator_cost_approved=True,
            source_sha256=source_sha256,
            config_sha256=config_sha256,
            runtime_sha256=runtime_sha256,
            raw_file_inventory=prov_inv,
        ),
    )
    cap_3b = capacity_search(
        _Probe(external3b_cap / 1.25),
        CalibrationConfig(
            model_id="external3b",
            operator_cost_approved=True,
            source_sha256=source_sha256,
            config_sha256=config_sha256,
            runtime_sha256=runtime_sha256,
            raw_file_inventory=prov_inv,
        ),
    )
    dl_7b = DeadlineCalibrationRun(
        model_id="main7b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1050,
        engine_total_ms=tuple(float(100 + (i % 900)) for i in range(1050)),
        source_sha256="1" * 64,
    )
    dl_3b = DeadlineCalibrationRun(
        model_id="external3b",
        stage="DEADLINE-CAL",
        seed=101,
        attempted_requests=1100,
        completed_requests=1040,
        engine_total_ms=tuple(float(50 + (i % 450)) for i in range(1040)),
        source_sha256="2" * 64,
    )
    skel = SkeletonSchedule(
        run_id="E3-rho040-s11",
        model_id="main7b",
        stage="E3",
        rho_nominal=0.40,
        unit_arrival_offsets_s=(0.5, 1.5, 3.0),
        skeleton_sha256="a" * 64,
    )
    freeze = freeze_rates_and_deadlines(
        {"main7b": cap_7b, "external3b": cap_3b},
        {"main7b": dl_7b, "external3b": dl_3b},
        (skel,),
        operator_cost_approved=True,
    )
    main_manifest = build_main_manifest(
        campaign_id=campaign_id,
        qualification_report=qual_rep,
        capacity_reports={"main7b": cap_7b, "external3b": cap_3b},
        scenario_freeze=freeze,
        source_sha256=source_sha256,
        config_sha256=config_sha256,
        runtime_sha256=runtime_sha256,
        raw_file_inventory=prov_inv,
        max_seconds=3600.0,
        max_usd=50.0,
    )
    approvals = {
        "schema_version": "paper1-nvidia-approvals-v2",
        "campaign_id": campaign_id,
        "manifest_sha256": str(main_manifest["manifest_sha256"]),
        "operator_cost_approved": True,
        "researcher_approval": "sig-r",
        "supervisor_approval": "sig-s",
    }
    return qual_rep, {"main7b": cap_7b, "external3b": cap_3b}, freeze, main_manifest, approvals


def test_p1_r3_1_advance_campaign_rejects_missing_main_manifest_at_main_ready() -> None:
    from paper1.nvidia_campaign import CampaignContext, CampaignState, advance_campaign

    qual_rep, cap_reps, freeze, _main_manifest, _approvals = _build_valid_upstream_and_main_manifest(
        "p1-nv-r3-1"
    )
    unrelated_sha = "f" * 64
    ctx_missing_manifest = CampaignContext(
        campaign_id="p1-nv-r3-1",
        state=CampaignState.ESTIMATED,
        human_approvals_verified=True,
        qualification_report=qual_rep,
        capacity_reports=cap_reps,
        scenario_freeze=freeze,
        main_manifest=None,
        approvals_payload={
            "schema_version": "paper1-nvidia-approvals-v2",
            "campaign_id": "p1-nv-r3-1",
            "manifest_sha256": unrelated_sha,
            "operator_cost_approved": True,
            "researcher_approval": "sig-r",
            "supervisor_approval": "sig-s",
        },
        manifest_sha256=unrelated_sha,
    )
    with pytest.raises(ValueError, match="main_manifest"):
        advance_campaign(ctx_missing_manifest)

    # MAIN_READY -> COLLECTING must also require main_manifest and re-verify upstream evidence
    ctx_collecting_missing_manifest = CampaignContext(
        campaign_id="p1-nv-r3-1",
        state=CampaignState.MAIN_READY,
        human_approvals_verified=True,
        qualification_report=qual_rep,
        capacity_reports=cap_reps,
        scenario_freeze=freeze,
        main_manifest=None,
        approvals_payload={
            "schema_version": "paper1-nvidia-approvals-v2",
            "campaign_id": "p1-nv-r3-1",
            "manifest_sha256": unrelated_sha,
            "operator_cost_approved": True,
            "researcher_approval": "sig-r",
            "supervisor_approval": "sig-s",
        },
        manifest_sha256=unrelated_sha,
    )
    with pytest.raises(ValueError, match="main_manifest"):
        advance_campaign(ctx_collecting_missing_manifest)


def test_p1_r3_2_runner_and_collect_reject_stage_manifest_and_require_main_manifest_and_approvals(
    tmp_path: Path,
) -> None:
    import json

    from paper1.nvidia_evidence import build_stage_manifest
    from tests.test_nvidia_campaign import FakeBackend

    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runs = expand_runs(config)[:1]
    stage_manifest = build_stage_manifest(
        campaign_id="p1-nv-r3-2",
        source_sha256="b" * 64,
        config_sha256="4" * 64,
        runtime_sha256="5" * 64,
        max_seconds=3600.0,
        max_usd=50.0,
    )

    # 1. Stage manifest must be rejected by CampaignRunner (cannot run main campaign with stage manifest)
    with pytest.raises(ValueError, match="main"):
        CampaignRunner(
            campaign_id="p1-nv-r3-2",
            root_dir=tmp_path / "campaigns",
            runs=runs,
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "manifest_sha256": stage_manifest["manifest_sha256"],
                "run_scope": "p1-nv-r3-2",
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            verified_manifest=stage_manifest,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )

    # 2. Even with a valid main_manifest, missing verified_approvals must be rejected
    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        "p1-nv-r3-2"
    )
    with pytest.raises(ValueError, match="approvals"):
        CampaignRunner(
            campaign_id="p1-nv-r3-2",
            root_dir=tmp_path / "campaigns",
            runs=runs,
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": "p1-nv-r3-2",
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            verified_manifest=main_manifest,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )

    # 3. Stage-scoped authorization (e.g., stage_scope="qualify") must be rejected for main collection
    with pytest.raises(ValueError, match="stage"):
        CampaignRunner(
            campaign_id="p1-nv-r3-2",
            root_dir=tmp_path / "campaigns",
            runs=runs,
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": "p1-nv-r3-2",
                "stage_scope": "qualify",
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )

    # 4. Pre-MAIN_READY ledger on disk (e.g., state="ESTIMATED") must not be auto-promoted or collected
    pre_ready_root = tmp_path / "pre-ready-campaigns"
    pre_ready_manifest_dir = pre_ready_root / "p1-nv-r3-2" / "manifest"
    pre_ready_manifest_dir.mkdir(parents=True, exist_ok=True)
    (pre_ready_manifest_dir / "campaign-ledger.json").write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-campaign-ledger-v1",
                "campaign_id": "p1-nv-r3-2",
                "state": "ESTIMATED",
                "manifest_sha256": main_manifest["manifest_sha256"],
                "hardware_fingerprint": {
                    "gpu_uuid": "GPU-1",
                    "image_digest": "sha256:" + "a" * 64,
                    "source_sha256": "b" * 64,
                },
                "authorized_ceiling": {
                    "manifest_sha256": main_manifest["manifest_sha256"],
                    "run_scope": "p1-nv-r3-2",
                    "max_seconds": 3600.0,
                    "max_usd": 50.0,
                },
                "runs": {},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="pre-MAIN_READY|ESTIMATED"):
        CampaignRunner(
            campaign_id="p1-nv-r3-2",
            root_dir=pre_ready_root,
            runs=runs,
            backend=FakeBackend(),
            hardware_fingerprint={
                "gpu_uuid": "GPU-1",
                "image_digest": "sha256:" + "a" * 64,
                "source_sha256": "b" * 64,
            },
            authorized_ceiling={
                "manifest_sha256": main_manifest["manifest_sha256"],
                "run_scope": "p1-nv-r3-2",
                "max_seconds": 3600.0,
                "max_usd": 50.0,
            },
            verified_manifest=main_manifest,
            verified_approvals=approvals,
            lambda_cap_by_model={"main7b": 9.5, "external3b": 15.5},
        )


def test_p1_r3_3_corrupted_replay_registry_or_ledger_fails_closed_and_preserves_file(
    tmp_path: Path,
) -> None:
    from paper1.nvidia_evidence import load_consumed_authorizations, record_authorization_usage

    campaigns_root = tmp_path / "corrupt-registry-root"
    campaigns_root.mkdir(parents=True, exist_ok=True)
    registry_path = campaigns_root / ".consumed-authorizations.json"
    corrupted_bytes = b"{corrupted-json-history-do-not-overwrite"
    registry_path.write_bytes(corrupted_bytes)

    with pytest.raises(ValueError, match="corrupted"):
        load_consumed_authorizations(campaigns_root)

    with pytest.raises(ValueError, match="corrupted"):
        record_authorization_usage(
            campaigns_root,
            campaign_id="p1-nv-r3-3",
            authorization_sha256="a" * 64,
            execution_id="exec-1",
            terminal=False,
        )
    # Corrupted registry file must be preserved intact on disk
    assert registry_path.read_bytes() == corrupted_bytes

    # Non-list JSON or malformed entry in registry must also fail closed and preserve file
    non_list_bytes = b'{"unexpected": "object"}'
    registry_path.write_bytes(non_list_bytes)
    with pytest.raises(ValueError, match="corrupted"):
        load_consumed_authorizations(campaigns_root)
    with pytest.raises(ValueError, match="corrupted"):
        record_authorization_usage(
            campaigns_root,
            campaign_id="p1-nv-r3-3",
            authorization_sha256="a" * 64,
        )
    assert registry_path.read_bytes() == non_list_bytes

    malformed_entry_bytes = b'[{"campaign_id": ""}]'
    registry_path.write_bytes(malformed_entry_bytes)
    with pytest.raises(ValueError, match="corrupted"):
        load_consumed_authorizations(campaigns_root)
    with pytest.raises(ValueError, match="corrupted"):
        record_authorization_usage(
            campaigns_root,
            campaign_id="p1-nv-r3-3",
            authorization_sha256="a" * 64,
        )
    assert registry_path.read_bytes() == malformed_entry_bytes

    # Remove registry and test corrupted campaign-ledger.json under campaigns_root
    registry_path.unlink()
    ledger_dir = campaigns_root / "p1-nv-r3-3" / "manifest"
    ledger_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = ledger_dir / "campaign-ledger.json"
    ledger_path.write_text("{bad-ledger-json", encoding="utf-8")
    with pytest.raises(ValueError, match="corrupted"):
        load_consumed_authorizations(campaigns_root)

