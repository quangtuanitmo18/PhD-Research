"""D-R3 (decision record 2026-11-13, signed option (a)): B0 frozen beside the winner, B0 oracle and
online CRPS on FINAL, and a Q1-serial prediction with the oracle kernel (Figure R2 inputs).

All quantities added here are reported only: no adequacy label, verdict, interval, rq row or
residual diagnostic may change because of them.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

import analysis.main.evaluate as ev
import analysis.main.service_model as sm
from analysis.main.evaluate import evaluate_final
from analysis.main.length_model import AnalysisContract, LengthModel, fit_length
from analysis.main.service_model import (
    ManifestIntegrityError,
    fit_service,
    freeze_models,
    load_frozen_model_bundle,
    model_manifest_payload,
    select_service_family,
    verify_model_manifest,
    write_frozen_model_bundle,
)
from tests.analysis.test_evaluation import (
    _build_t9_frozen_manifest_and_dataset,
    _build_t10_synthetic_run_bundle,
)

_LEGACY_MANIFEST_KEYS = {
    "schema_version",
    "frozen",
    "winning_family",
    "service_model",
    "length_model",
    "mean_crps_by_family",
    "selection_report",
    "freeze_context",
}
_UNRESOLVED_RUN2 = 7


@dataclass(frozen=True)
class _Fixture:
    contract: AnalysisContract
    train_rows: tuple[dict[str, Any], ...]
    length_model: LengthModel
    sel_report: sm.SelectionReport
    baseline: sm.ServiceModel
    ctx: sm.FreezeContext
    bundles: tuple[dict[str, Any], ...]


@pytest.fixture(scope="module")
def fx() -> _Fixture:
    _, _, ds, _ = _build_t9_frozen_manifest_and_dataset()
    contract = AnalysisContract()
    length_model = fit_length(ds.train_rows, contract)
    sel_report = select_service_family(
        ds.train_rows,
        ds.selection_rows,
        families=("lognormal_q",),
        contract=contract,
        length_model=length_model,
    )
    baseline = fit_service(ds.train_rows, "token_linear", contract)
    s0_fit = sm.fit_s0(
        ds.train_rows,
        winning_family=sel_report.winning_family,
        contract=contract,
        length_model=length_model,
        policy=sm.S0Policy(min_rows_per_mode=30),
    )
    x_fixed = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    z_fixed = {"c_adm": 1, "q_adm": 0}
    svc = sel_report.winning_model
    pred_es, _ = sm.online_service_moments(svc, length_model, x_fixed, z_fixed, 32)
    specs, _ = sm.online_mixture_components(svc, length_model, x_fixed, z_fixed, 32)
    q10_s = sm.distribution_quantile(specs[0], 0.10)
    q90_s = sm.distribution_quantile(specs[0], 0.90)

    bundles: list[dict[str, Any]] = []
    sched_map: dict[str, str] = {}
    for r_idx in range(2):
        run_id = f"dr3_e3_060_r{r_idx + 1}"
        b, sha = _build_t10_synthetic_run_bundle(
            run_id=run_id,
            stage="E3",
            arrival_mode="POISSON_RHO",
            rho_target=0.60,
            planned_rate_rps=0.60 / pred_es,
            n_records=300,
            unresolved_count=_UNRESOLVED_RUN2 if r_idx == 1 else 0,
            q1_pred=None,
            pred_service_mean_s=pred_es,
            pred_service_q10_s=q10_s,
            pred_service_q90_s=q90_s,
            rng_seed=730 + r_idx,
        )
        bundles.append(b)
        sched_map[run_id] = sha

    q_policy = sm.QueuePolicy(mc_replications=10, base_seed=20261013, final_schedule_sha256_by_run=sched_map)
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
        evaluation_policy=sm.build_t10_evaluation_policy(
            deadlines_s=(0.5, 1.0, 2.0),
            queue_policy=q_policy,
            uncertainty_policy=sm.UncertaintyPolicy(),
        ),
        s0_identity=sm.s0_identity_payload(s0_fit),
        crps_policy=sel_report.crps_policy,
    )
    return _Fixture(
        contract=contract,
        train_rows=tuple(ds.train_rows),
        length_model=length_model,
        sel_report=sel_report,
        baseline=baseline,
        ctx=ctx,
        bundles=tuple(bundles),
    )


def _freeze(fx: _Fixture, *, baseline: sm.ServiceModel | None) -> sm.ModelManifest:
    models: dict[str, Any] = {"length": fx.length_model, "service": fx.sel_report.winning_model}
    if baseline is not None:
        models["baseline"] = baseline
    return freeze_models(models, fx.sel_report, freeze_context=fx.ctx)


@pytest.fixture(scope="module")
def reports(fx: _Fixture) -> dict[str, Any]:
    m_with = _freeze(fx, baseline=fx.baseline)
    m_without = _freeze(fx, baseline=None)
    r_with = evaluate_final(m_with, copy.deepcopy(list(fx.bundles)), expected_manifest_sha256=str(m_with.manifest_sha256))
    r_without = evaluate_final(
        m_without, copy.deepcopy(list(fx.bundles)), expected_manifest_sha256=str(m_without.manifest_sha256)
    )
    return {"with": (m_with, r_with), "without": (m_without, r_without)}


# --- manifest -------------------------------------------------------------------------------


def test_dr3_freeze_without_baseline_keeps_legacy_payload(fx: _Fixture) -> None:
    manifest = _freeze(fx, baseline=None)
    assert manifest.baseline_service_model is None
    assert set(model_manifest_payload(manifest)) == _LEGACY_MANIFEST_KEYS
    # Deterministic: the same inputs give the same digest, and it differs from a B0 manifest.
    assert _freeze(fx, baseline=None).manifest_sha256 == manifest.manifest_sha256
    assert _freeze(fx, baseline=fx.baseline).manifest_sha256 != manifest.manifest_sha256


def test_dr3_freeze_with_baseline_stores_and_hashes_it(fx: _Fixture) -> None:
    manifest = _freeze(fx, baseline=fx.baseline)
    assert manifest.baseline_service_model == fx.baseline
    payload = model_manifest_payload(manifest)
    assert set(payload) == _LEGACY_MANIFEST_KEYS | {"baseline_service_model"}
    assert payload["baseline_service_model"]["family"] == "token_linear"  # type: ignore[index]
    verify_model_manifest(manifest, str(manifest.manifest_sha256))

    # Tampering with the stored B0 breaks verification.
    other_b0 = fit_service(list(fx.train_rows)[: len(fx.train_rows) // 2], "token_linear", fx.contract)
    assert other_b0 != fx.baseline
    with pytest.raises(ManifestIntegrityError, match="SHA-256"):
        verify_model_manifest(replace(manifest, baseline_service_model=other_b0), str(manifest.manifest_sha256))
    # A different B0 gives a different digest.
    assert _freeze(fx, baseline=other_b0).manifest_sha256 != manifest.manifest_sha256


def test_dr3_baseline_must_be_token_linear_and_keys_exact(fx: _Fixture) -> None:
    lognormal = fit_service(list(fx.train_rows), "lognormal", fx.contract)
    with pytest.raises(ManifestIntegrityError, match="token_linear"):
        _freeze(fx, baseline=lognormal)
    with pytest.raises(ManifestIntegrityError, match="ServiceModel"):
        freeze_models(
            {"length": fx.length_model, "service": fx.sel_report.winning_model, "baseline": None},
            fx.sel_report,
            freeze_context=fx.ctx,
        )
    with pytest.raises(ManifestIntegrityError, match="exact keys"):
        freeze_models(
            {"length": fx.length_model, "service": fx.sel_report.winning_model, "b0": fx.baseline},
            fx.sel_report,
            freeze_context=fx.ctx,
        )


@pytest.mark.parametrize("with_baseline", [True, False])
def test_dr3_bundle_round_trip(fx: _Fixture, tmp_path: Path, with_baseline: bool) -> None:
    manifest = _freeze(fx, baseline=fx.baseline if with_baseline else None)
    out = write_frozen_model_bundle(manifest, tmp_path / "frozen")
    stored = json.loads(Path(out["manifest_path"]).read_text(encoding="utf-8"))
    assert ("baseline_service_model" in stored) is with_baseline
    loaded, sha = load_frozen_model_bundle(
        Path(out["manifest_path"]),
        Path(out["receipt_path"]),
        expected_receipt_sha256=str(out["receipt_sha256"]),
    )
    assert sha == manifest.manifest_sha256
    assert loaded.baseline_service_model == manifest.baseline_service_model
    assert loaded == manifest


@pytest.mark.parametrize("with_baseline", [True, False])
def test_dr3_final_init_verifier_accepts_optional_baseline(
    fx: _Fixture, tmp_path: Path, with_baseline: bool
) -> None:
    """src/paper1 FINAL initialisation check accepts B0 (authorised 2026-11-13) and still binds it."""
    from paper1.nvidia_evidence import verify_final_model_freeze_bundle

    manifest = _freeze(fx, baseline=fx.baseline if with_baseline else None)
    out = write_frozen_model_bundle(manifest, tmp_path / "frozen")
    paths = {"manifest_path": Path(out["manifest_path"]), "receipt_path": Path(out["receipt_path"])}
    try:
        verify_final_model_freeze_bundle(**paths, expected_receipt_sha256=str(out["receipt_sha256"]))
    except ValueError as exc:  # other provenance checks may apply; the key set must not be the reason
        assert "keys mismatch" not in str(exc) and "baseline" not in str(exc)


def test_dr3_final_init_verifier_rejects_unknown_key_and_wrong_baseline(fx: _Fixture, tmp_path: Path) -> None:
    import paper1.nvidia_evidence as ev_mod
    from paper1.nvidia_evidence import verify_final_model_freeze_bundle

    manifest = _freeze(fx, baseline=fx.baseline)
    out = write_frozen_model_bundle(manifest, tmp_path / "frozen")
    mpath = Path(out["manifest_path"])
    for mutate, match in (
        (lambda d: d.update({"extra_key": 1}), "keys mismatch"),
        (lambda d: d["baseline_service_model"].update({"family": "lognormal"}), "token_linear"),
    ):
        body = json.loads(mpath.read_text(encoding="utf-8"))
        mutate(body)
        tag = match.replace(" ", "_")
        bad = tmp_path / f"bad-{tag}.json"
        bad.write_text(json.dumps(body), encoding="utf-8")
        # re-point the (unanchored) receipt at the mutated file so the key / baseline checks are reached
        receipt = json.loads(Path(out["receipt_path"]).read_text(encoding="utf-8"))
        receipt["manifest_file_sha256"] = hashlib.sha256(bad.read_bytes()).hexdigest()
        receipt["receipt_sha256"] = ev_mod._freeze_receipt_payload_sha256(
            {k: v for k, v in receipt.items() if k != "receipt_sha256"}
        )
        bad_receipt = tmp_path / f"receipt-{tag}.json"
        bad_receipt.write_text(json.dumps(receipt), encoding="utf-8")
        with pytest.raises(ValueError, match=match):
            verify_final_model_freeze_bundle(manifest_path=bad, receipt_path=bad_receipt)


# --- FINAL report ---------------------------------------------------------------------------


def test_dr3_final_report_b0_keys(reports: dict[str, Any]) -> None:
    _, r_with = reports["with"]
    _, r_without = reports["without"]
    assert r_with.schema_version == "paper1-final-evaluation-report-v3"
    for se in r_with.service_evaluation.values():
        assert se["b0_status"] == "FROZEN"
        assert se["mean_b0_oracle_crps_s"] is not None and se["mean_b0_oracle_crps_s"] > 0.0
        assert se["mean_b0_online_crps_s"] is not None and se["mean_b0_online_crps_s"] > 0.0
    for se in r_without.service_evaluation.values():
        assert se["b0_status"] == "NOT_FROZEN"
        assert se["mean_b0_oracle_crps_s"] is None
        assert se["mean_b0_online_crps_s"] is None


def test_dr3_q1_serial_oracle_present_with_fallback_count(reports: dict[str, Any]) -> None:
    _, r_with = reports["with"]
    (stratum,) = r_with.strata.values()
    ladder = stratum["queue_ladder"]
    oracle = ladder["Q1-serial-oracle"]
    serial = ladder["Q1-serial"]
    assert serial["status"] == "SIMULATED"
    assert oracle["status"] == "SIMULATED"
    assert oracle["queue_model"] == "Q1-serial-oracle"
    # same S0 kernel as the online Q1-serial; only N differs (display record 2.3, P1-A01)
    assert oracle["kernel"] == "ORACLE_REALISED_N_S0_SERVICE_MODEL"
    assert oracle["replications"] == serial["replications"]
    assert oracle["reported_only"] is True
    # Run 2 has _UNRESOLVED_RUN2 non-completed records; FINITE_WINDOW_EMPTY_START has no warm-up.
    assert oracle["oracle_kernel_fallback_attempts_by_run"] == {
        "dr3_e3_060_r1": 0,
        "dr3_e3_060_r2": _UNRESOLVED_RUN2,
    }
    assert oracle["oracle_kernel_fallback_attempts"] == _UNRESOLVED_RUN2
    for field_name in ("mean_wait_s", "p99_total_s", "mean_service_s", "equal_run_mean_p99_total_s"):
        assert oracle[field_name] is not None
    # Same summary fields as Q1-serial (plus the D-R3 additions).
    assert set(serial) <= set(oracle)


def test_dr3_oracle_sampler_uses_realised_n_and_falls_back(fx: _Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle = copy.deepcopy(fx.bundles[1])
    recs = bundle["records"]
    for i, rec in enumerate(recs):
        if rec["completed"]:
            rec["output_tokens"] = 5 + (i % 3)
    del recs[0]["request_id"]  # no join key -> fallback (and still completed)
    expected_fallback = _UNRESOLVED_RUN2 + 1
    q_policy = sm.QueuePolicy.from_payload(fx.ctx.evaluation_policy["queue_policy"])  # type: ignore[arg-type]
    sc_bundle = copy.deepcopy(fx.bundles[1])
    sc = ev.build_queue_scenario(sc_bundle, queue_policy=q_policy)

    oracle_ns: list[int] = []
    online_caps: list[int] = []
    real_sample_service = ev.sample_service
    real_online = ev.sample_online_service

    def _spy_service(model, x, z, n, rng):  # type: ignore[no-untyped-def]
        assert z == {"c_adm": 1, "q_adm": 0}
        oracle_ns.append(int(n))
        return real_sample_service(model, x, z, n, rng)

    def _spy_online(model, length, x, z, m, rng):  # type: ignore[no-untyped-def]
        assert z == {"c_adm": 1, "q_adm": 0}
        online_caps.append(int(m))
        return real_online(model, length, x, z, m, rng)

    monkeypatch.setattr(ev, "sample_service", _spy_service)
    monkeypatch.setattr(ev, "sample_online_service", _spy_online)
    out = ev._q1_serial_oracle_kernel_prediction(
        [sc],
        [bundle],
        service_model=fx.sel_report.winning_model,
        length_model=fx.length_model,
        queue_policy=q_policy,
        deadlines_s=(0.5, 1.0, 2.0),
    )
    n_att = len(sc.measurement_attempts)
    reps = q_policy.mc_replications
    assert out["oracle_kernel_fallback_attempts"] == expected_fallback
    assert len(online_caps) == expected_fallback * reps
    assert len(oracle_ns) == (n_att - expected_fallback) * reps
    assert set(oracle_ns) == {5, 6, 7}


def test_dr3_additions_do_not_change_labels_or_q1_serial(
    fx: _Fixture, reports: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    m_with, r_with = reports["with"]
    m_without, r_without = reports["without"]

    def _strip(report: Any, sha: str) -> str:
        strata = copy.deepcopy({k: dict(v) for k, v in report.strata.items()})
        for st in strata.values():
            st["queue_ladder"] = {k: v for k, v in st["queue_ladder"].items() if k != "Q1-serial-oracle"}
            st["service_evaluation"] = {
                k: v for k, v in st["service_evaluation"].items() if "b0" not in k
            }
        body = {
            "metrics": dict(report.metrics),
            "adequacy": dict(report.adequacy),
            # evaluation_digest hashes the whole strata dict, so it moves with the D-R3 keys by design.
            "rq_rows": [{k: v for k, v in r.items() if k != "evaluation_digest"} for r in report.rq_rows],
            "strata": strata,
            "point_errors": dict(report.point_errors),
            "bootstrap_ci": dict(report.bootstrap_ci),
        }
        return json.dumps(body, sort_keys=True, default=str).replace(sha, "<sha>")

    base_text = _strip(r_without, str(m_without.manifest_sha256))
    assert _strip(r_with, str(m_with.manifest_sha256)) == base_text

    # With the oracle step replaced by a stub, everything else is unchanged too.
    def _stub(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"queue_model": "Q1-serial-oracle", "status": "STUB"}

    monkeypatch.setattr(ev, "_q1_serial_oracle_kernel_prediction", _stub)
    r_stub = evaluate_final(
        m_without, copy.deepcopy(list(fx.bundles)), expected_manifest_sha256=str(m_without.manifest_sha256)
    )
    assert _strip(r_stub, str(m_without.manifest_sha256)) == base_text
    (st_stub,) = r_stub.strata.values()
    (st_base,) = r_without.strata.values()
    assert st_stub["queue_ladder"]["Q1-serial"] == st_base["queue_ladder"]["Q1-serial"]
    assert st_stub["adequacy"] == st_base["adequacy"]


def test_dr3_v2_report_has_no_b0_or_oracle_entries() -> None:
    manifest, sha, ds, _ = _build_t9_frozen_manifest_and_dataset()
    report = evaluate_final(manifest, copy.deepcopy(list(ds.final_bundles)), expected_manifest_sha256=sha)
    assert report.schema_version == "paper1-final-evaluation-report-v2"
    for st in report.strata.values():
        assert "Q1-serial-oracle" not in st["queue_ladder"]
        assert not any("b0" in k for k in st["service_evaluation"])
