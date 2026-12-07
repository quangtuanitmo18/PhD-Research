"""Rehearsal defect D3: the operator tool writes the closing stage authorization request.

Category A, reviewer ruling 2026-12-07 C.6. ``paper1ctl closing-check`` (the S6 closing capacity
check of the signed sample-size record 2026-12-04 §5 S6 / §6D, pre-DEV note 2026-12-05 §3) needs a
stage authorization with ``stage_scope`` "closing"; ``prepare-operator-inputs.py stage --scope``
accepted only qualify and estimate, so closing-check refused AUTH_IS_NONE in the three-campaign
rehearsal. The closing scope follows the estimate pattern exactly: bound to the verified
qualification report, installed as a transition from the active estimate stage manifest.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from tests.operator_workflow_fixtures import (
    PREPARE_INPUTS_SCRIPT,
    OperatorWorkflowFixture,
    operator_fixture,
)

__all__ = ["operator_fixture"]


def _helper():
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sign(prep: Path, out: Path) -> Path:
    payload = json.loads((prep / "authorization.request.json").read_text(encoding="utf-8"))
    payload["schema_version"] = "paper1-nvidia-authorization-v1"
    payload["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
    payload["evidence_kind"] = "OFFLINE_FIXTURE"
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return out


def _stage_argv(fx: OperatorWorkflowFixture, out: Path) -> list[str]:
    return ["stage", "--campaign", fx.campaign_id, "--root", str(fx.root), "--scope", "closing",
            "--release", str(fx.release_path), "--max-seconds", "14400", "--max-usd", "10.0",
            "--output-dir", str(out)]


def test_stage_scope_closing_is_refused_before_qualification(operator_fixture: OperatorWorkflowFixture) -> None:
    out = operator_fixture.tmp_path / "closing-before-qual"
    proc = operator_fixture.run_input_script_raw(*_stage_argv(operator_fixture, out))
    assert proc.returncode != 0
    assert "invalid choice" not in proc.stderr  # the scope itself is accepted
    assert not out.exists()


def test_closing_stage_authorization_is_written_installed_and_accepted(
    operator_fixture: OperatorWorkflowFixture,
) -> None:
    from paper1.nvidia_commands import _require_valid_manifest_authorization

    fx = operator_fixture
    helper = _helper()
    qual_prep = fx.run_input_script("stage", scope="qualify")
    helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="qualify",
                                         candidate_stage_manifest=qual_prep / "stage-manifest.json")
    fx.seed_qualification_and_calibration()
    est_prep = fx.run_input_script("stage", scope="estimate")
    est_bytes = (est_prep / "stage-manifest.json").read_bytes()

    close_prep = fx.run_input_script("stage", scope="closing")
    request = json.loads((close_prep / "authorization.request.json").read_text(encoding="utf-8"))
    assert request["stage_scope"] == "closing"
    assert request["request_status"] == "UNSIGNED_HUMAN_CHECKPOINT_REQUIRED"
    manifest = json.loads((close_prep / "stage-manifest.json").read_text(encoding="utf-8"))
    assert manifest["stage_scope"] == "closing" and manifest["manifest_sha256"] == request["manifest_sha256"]

    # DEV-shaped sequence: qualify -> estimate -> closing (the estimate manifest is archived)
    helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="estimate",
                                         candidate_stage_manifest=est_prep / "stage-manifest.json")
    res = helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="closing",
                                               candidate_stage_manifest=close_prep / "stage-manifest.json")
    assert res["status"] == "TRANSITIONED" and res["stage_scope"] == "closing"
    history = fx.campaign / "manifest" / "stage-history" / "estimate-stage-manifest.json"
    assert history.read_bytes() == est_bytes
    assert (fx.campaign / "manifest" / "stage-history" / "qualify-stage-manifest.json").is_file()

    auth = _sign(close_prep, fx.tmp_path / "closing-authorization.json")
    # the consumer closing-check uses (nvidia_commands.py, stage_scope "closing") accepts it ...
    assert _require_valid_manifest_authorization(auth, expected_scope=fx.campaign_id, campaign_dir=fx.campaign,
                                                 stage_scope="closing") is not None
    # ... and it is no estimate authorization, nor is an estimate one a closing authorization
    assert _require_valid_manifest_authorization(auth, expected_scope=fx.campaign_id, campaign_dir=fx.campaign,
                                                 stage_scope="estimate") is None
    est_auth = _sign(est_prep, fx.tmp_path / "estimate-authorization.json")
    assert _require_valid_manifest_authorization(est_auth, expected_scope=fx.campaign_id, campaign_dir=fx.campaign,
                                                 stage_scope="closing") is None


def test_closing_install_refuses_provenance_drift(operator_fixture: OperatorWorkflowFixture) -> None:
    from paper1.nvidia_evidence import canonical_sha256

    fx = operator_fixture
    helper = _helper()
    qual_prep = fx.run_input_script("stage", scope="qualify")
    helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="qualify",
                                         candidate_stage_manifest=qual_prep / "stage-manifest.json")
    fx.seed_qualification_and_calibration()
    est_prep = fx.run_input_script("stage", scope="estimate")
    helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="estimate",
                                         candidate_stage_manifest=est_prep / "stage-manifest.json")
    close_prep = fx.run_input_script("stage", scope="closing")
    active = fx.campaign / "manifest" / "stage-manifest.json"
    est_active = active.read_bytes()

    qual_path = fx.campaign / "qualification" / "qualification-report.json"
    drifted = json.loads(qual_path.read_text(encoding="utf-8"))
    drifted["source_sha256"] = "f" * 64
    drifted.pop("evidence_sha256", None)
    drifted["evidence_sha256"] = canonical_sha256(drifted)
    qual_path.write_text(json.dumps(drifted, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="closing candidate stage-manifest provenance"):
        helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="closing",
                                             candidate_stage_manifest=close_prep / "stage-manifest.json")
    assert active.read_bytes() == est_active
    out = fx.tmp_path / "drift-closing"
    assert fx.run_input_script_raw(*_stage_argv(fx, out)).returncode != 0
    assert not out.exists()


def test_final_shaped_closing_from_qualify(operator_fixture: OperatorWorkflowFixture) -> None:
    """Record 1 §9 (reviewer decision 2026-12-07): FINAL qualifies on itself and never runs estimate,
    so the S6 closing stage replaces an active qualify manifest, archived under its own scope name."""
    from paper1.nvidia_commands import _require_valid_manifest_authorization

    fx = operator_fixture
    helper = _helper()
    qual_prep = fx.run_input_script("stage", scope="qualify")
    qual_bytes = (qual_prep / "stage-manifest.json").read_bytes()
    helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="qualify",
                                         candidate_stage_manifest=qual_prep / "stage-manifest.json")
    fx.seed_qualification_and_calibration()
    close_prep = fx.run_input_script("stage", scope="closing")
    res = helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="closing",
                                               candidate_stage_manifest=close_prep / "stage-manifest.json")
    assert res["status"] == "TRANSITIONED" and res["stage_scope"] == "closing"
    history = fx.campaign / "manifest" / "stage-history"
    assert (history / "qualify-stage-manifest.json").read_bytes() == qual_bytes
    assert not (history / "estimate-stage-manifest.json").exists()
    assert res["archived_previous_stage_manifest"] == str((history / "qualify-stage-manifest.json").resolve())
    auth = _sign(close_prep, fx.tmp_path / "closing-authorization.json")
    assert _require_valid_manifest_authorization(auth, expected_scope=fx.campaign_id, campaign_dir=fx.campaign,
                                                 stage_scope="closing") is not None
    # a second closing install cannot replace the active closing manifest
    with pytest.raises(ValueError, match="stage_scope mismatch"):
        helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="closing",
                                             candidate_stage_manifest=close_prep / "stage-manifest.json")


def test_estimate_still_transitions_only_from_qualify(operator_fixture: OperatorWorkflowFixture) -> None:
    fx = operator_fixture
    helper = _helper()
    qual_prep = fx.run_input_script("stage", scope="qualify")
    helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="qualify",
                                         candidate_stage_manifest=qual_prep / "stage-manifest.json")
    fx.seed_qualification_and_calibration()
    close_prep = fx.run_input_script("stage", scope="closing")
    est_prep = fx.run_input_script("stage", scope="estimate")
    helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="closing",
                                         candidate_stage_manifest=close_prep / "stage-manifest.json")
    with pytest.raises(ValueError, match="stage_scope mismatch"):
        helper.install_active_stage_manifest(fx.campaign, campaign_id=fx.campaign_id, stage_scope="estimate",
                                             candidate_stage_manifest=est_prep / "stage-manifest.json")
