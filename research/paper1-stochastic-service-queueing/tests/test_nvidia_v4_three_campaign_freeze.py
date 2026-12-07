"""Config-digest note option A' (signed 2026-12-07), condition 6: DEV, DEV-3B and FINAL as three
separate fixture campaigns, each with its own contract digest and its own real-shaped preflight.

Both freezes of the signed pod order (the DEV-3B scenario freeze and the FINAL scenario freeze)
must pass; every weakened case must be refused.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_calibration import host_identity_evidence
from paper1.nvidia_evidence import canonical_sha256, verify_manifest_integrity
from paper1.nvidia_v4_calibration_provenance import (
    HOST_IDENTITY_RECORD_TEMPLATE,
    SOURCE_PREFLIGHT_COPY_TEMPLATE,
)
from tests.v4_three_campaign_fixture import (
    DEV,
    DEV_3B,
    FINAL,
    PILOT,
    ThreeCampaigns,
)


@pytest.fixture
def camps(tmp_path: Path) -> ThreeCampaigns:
    c = ThreeCampaigns(tmp_path)
    c.build_dev()
    return c


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _restamp_capacity(camps: ThreeCampaigns, cid: str, model_id: str, config_sha256: str) -> None:
    """Rewrite one capacity report of ``cid`` as if its estimate had run under another contract."""
    camps.calibrate(cid, model_id, config_sha256=config_sha256)


# ---- the two freezes pass ------------------------------------------------------------------------
def test_dev3b_and_final_scenario_freezes_pass_on_three_separate_campaigns(camps: ThreeCampaigns) -> None:
    camps.build_dev3b()
    scen = _json(camps.dir(DEV_3B) / "qualification" / "scenario-freeze.json")
    assert sorted(scen["capacities_rps"]) == ["external3b", "main7b"]
    # the freeze record keeps both signed digests, per model
    assert scen["capacity_provenance"] == {
        "main7b": {"source_campaign_id": DEV, "config_sha256": camps.config_sha256[DEV],
                   "runtime_sha256": camps.runtime_sha256[DEV]},
        "external3b": {"source_campaign_id": DEV_3B, "config_sha256": camps.config_sha256[DEV_3B],
                       "runtime_sha256": camps.runtime_sha256[DEV_3B]},
    }
    assert scen["config_sha256"] == camps.config_sha256[DEV_3B]

    camps.build_final()
    manifest, _freeze = camps.candidate(FINAL)
    assert manifest["contract_mode"] == "FINAL"
    assert manifest["calibration_config_sha256"] == {
        "main7b": camps.config_sha256[DEV], "external3b": camps.config_sha256[DEV_3B],
    }
    assert manifest["calibration_reuse_verdict"]["reuse_mode"] == "SHARED_CALIBRATION_REUSED"
    assert manifest["calibration_reuse_verdict"]["drifted_keys"] == []
    # C8 on real-shaped inputs: the FINAL freeze carries the DEV calibrations unchanged
    assert manifest["scenario_freeze"]["capacities_rps"] == scen["capacities_rps"]
    # collect re-verification of the manifest accepts it
    verify_manifest_integrity(manifest, campaign_id=FINAL, require_main_schema=True, expected_stage_scope="main")
    assert camps.freeze(FINAL) == 0


def test_raw_inventory_key_collision_no_longer_refuses(camps: ThreeCampaigns) -> None:
    """The three campaigns' ``qualification/overhead.json`` digests differ (one key, three values)."""
    camps.build_dev3b()
    camps.build_final()
    digests = {
        cid: _json(camps.dir(cid) / "qualification" / "qualification-report.json")["raw_file_inventory"][
            "qualification/overhead.json"]
        for cid in (DEV, DEV_3B, FINAL)
    }
    assert len(set(digests.values())) == 3
    manifest, _ = camps.candidate(FINAL)
    inv = manifest["raw_file_inventory"]
    assert inv["qualification/overhead.json"] == digests[FINAL]
    assert inv[f"{DEV}/qualification/overhead.json"] == digests[DEV]
    assert inv[f"{DEV_3B}/qualification/overhead.json"] == digests[DEV_3B]


# ---- runtime: stable fields, same host -----------------------------------------------------------
@pytest.mark.parametrize(
    "field,value",
    [("image_digest", "sha256:" + "e" * 64), ("vllm_version", "0.26.0"),
     ("effective_serving_config_sha256", "8" * 64)],
)
def test_a_changed_stable_field_is_refused(camps: ThreeCampaigns, field: str, value: str) -> None:
    camps.build_dev3b()
    camps.build_final(**{field: value})
    with pytest.raises(ValueError, match=field):
        camps.candidate(FINAL)


def test_a_changed_stable_field_in_dev3b_is_refused_by_its_own_freeze(camps: ThreeCampaigns) -> None:
    camps.build_dev3b(freeze=False, effective_serving_config_sha256="8" * 64)
    with pytest.raises(ValueError, match="effective_serving_config_sha256"):
        camps.candidate(DEV_3B)


def test_a_gpu_uuid_change_without_host_records_is_refused(camps: ThreeCampaigns) -> None:
    camps.build_dev3b()
    camps.build_final(gpu_uuid="GPU-2222")
    with pytest.raises(ValueError, match="R4.12 host record"):
        camps.candidate(FINAL)


def _write_host_records(camps: ThreeCampaigns, cid: str, new: dict[str, float]) -> None:
    for model_id in ("main7b", "external3b"):
        frozen = _json(camps.dir(cid) / "qualification" / f"capacity-{model_id}.json")["lambda_cap_hat_rps"]
        rec = host_identity_evidence(model_id, frozen, frozen * new[model_id])
        (camps.dir(cid) / "qualification" / HOST_IDENTITY_RECORD_TEMPLATE.format(model_id=model_id)).write_text(
            json.dumps(rec), encoding="utf-8")


def test_a_gpu_uuid_change_with_two_passing_host_records_is_accepted(camps: ThreeCampaigns, monkeypatch) -> None:
    camps.build_dev3b()
    camps.build_final(gpu_uuid="GPU-2222")
    _write_host_records(camps, FINAL, {"main7b": 1.02, "external3b": 0.97})
    calls: list[str] = []
    import paper1.nvidia_calibration as cal

    original = cal.host_identity_evidence

    def spy(model_id, frozen, new):
        calls.append(model_id)
        return original(model_id, frozen, new)

    monkeypatch.setattr(cal, "host_identity_evidence", spy)
    manifest, _ = camps.candidate(FINAL)
    assert sorted(calls) == ["external3b", "main7b"]  # host_identity_evidence is actually called
    assert manifest["calibration_reuse_verdict"]["drifted_keys"] == ["gpu_uuid"]


def test_a_host_record_that_does_not_allow_final_is_refused(camps: ThreeCampaigns) -> None:
    camps.build_dev3b()
    camps.build_final(gpu_uuid="GPU-2222")
    _write_host_records(camps, FINAL, {"main7b": 1.02, "external3b": 0.90})
    with pytest.raises(ValueError, match="final_may_start"):
        camps.candidate(FINAL)


def test_a_missing_dev3b_preflight_copy_is_refused(camps: ThreeCampaigns) -> None:
    camps.build_dev3b()
    final = camps.build_final()
    (final / "qualification" / SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=DEV_3B)).unlink()
    with pytest.raises(ValueError, match=f"source-preflight-report-{DEV_3B}.json"):
        camps.candidate(FINAL)


def test_a_missing_dev_preflight_copy_is_refused_in_dev3b(camps: ThreeCampaigns) -> None:
    camps.build_dev3b(freeze=False)
    (camps.dir(DEV_3B) / "qualification" / SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=DEV)).unlink()
    with pytest.raises(ValueError, match=f"source-preflight-report-{DEV}.json"):
        camps.candidate(DEV_3B)


def test_a_preflight_copy_of_another_capture_is_refused(camps: ThreeCampaigns) -> None:
    """The copy's evidence_sha256 must equal the capacity report's runtime_sha256."""
    camps.build_dev3b()
    final = camps.build_final()
    name = SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=DEV)
    other = camps.preflight_dict(DEV, gpu_temperature_c=60.0)  # a later capture, same stable fields
    (final / "qualification" / name).write_text(json.dumps(other), encoding="utf-8")
    with pytest.raises(ValueError, match="runtime_sha256"):
        camps.candidate(FINAL)


# ---- config: exactly the two signed digests ------------------------------------------------------
def test_swapped_config_digests_are_refused_both_directions(camps: ThreeCampaigns) -> None:
    camps.build_dev3b(freeze=False)
    _restamp_capacity(camps, DEV_3B, "external3b", camps.config_sha256[DEV])
    with pytest.raises(ValueError, match="external3b.*signed contract digest"):
        camps.candidate(DEV_3B)

    _restamp_capacity(camps, DEV_3B, "external3b", camps.config_sha256[DEV_3B])
    _restamp_capacity(camps, DEV_3B, "main7b", camps.config_sha256[DEV_3B])
    with pytest.raises(ValueError, match="main7b.*signed contract digest"):
        camps.candidate(DEV_3B)


def test_a_pilot_contract_digest_is_refused(camps: ThreeCampaigns) -> None:
    camps.build_dev3b(freeze=False)
    _restamp_capacity(camps, DEV_3B, "external3b", camps.config_sha256[PILOT])
    with pytest.raises(ValueError, match="signed contract digest"):
        camps.candidate(DEV_3B)


def test_a_source_sha256_mismatch_is_refused(camps: ThreeCampaigns) -> None:
    camps.build_dev3b(freeze=False)
    cap_path = camps.dir(DEV_3B) / "qualification" / "capacity-main7b.json"
    cap = _json(cap_path)
    cap["source_sha256"] = "f" * 64
    body = {k: v for k, v in cap.items() if k != "evidence_sha256"}
    cap["evidence_sha256"] = canonical_sha256(body)
    cap_path.write_text(json.dumps(cap), encoding="utf-8")
    with pytest.raises(ValueError, match="source_sha256"):
        camps.candidate(DEV_3B)


def test_a_release_descriptor_of_another_source_is_refused(camps: ThreeCampaigns) -> None:
    camps.build_dev3b(freeze=False)
    rel_path = camps.dir(DEV_3B) / "manifest" / "release.json"
    rel = _json(rel_path)
    rel["file_digests"]["tracked.txt"] = "0" * 64
    rel_path.write_text(json.dumps(rel), encoding="utf-8")
    with pytest.raises(ValueError, match="build_code_sha256"):
        camps.candidate(DEV_3B)


def test_collect_reverification_refuses_a_third_config_digest(camps: ThreeCampaigns) -> None:
    camps.build_dev3b()
    camps.build_final()
    manifest, _ = camps.candidate(FINAL)
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    body["calibration_config_sha256"] = {**body["calibration_config_sha256"], "external3b": camps.config_sha256[PILOT]}
    with pytest.raises(ValueError, match="config_sha256"):
        verify_manifest_integrity({**body, "manifest_sha256": canonical_sha256(body)}, campaign_id=FINAL)


def test_collect_reuse_check_fails_closed_without_a_preflight_copy(camps: ThreeCampaigns) -> None:
    """The reuse check called by collect: a missing copy refuses; it never compares FINAL with itself."""
    from paper1.nvidia_qualification import (
        preflight_report_from_dict,
        qualification_report_from_dict,
    )

    camps.build_dev3b()
    final = camps.build_final()
    pre = preflight_report_from_dict(_json(final / "qualification" / "preflight-report.json"))
    q = qualification_report_from_dict(_json(final / "qualification" / "qualification-report.json"))
    verdict = cmds._verify_cli_shared_calibration_reuse(final, pre_rep=pre, q_rep=q, campaign_id=FINAL)
    assert verdict["reuse_mode"] == "SHARED_CALIBRATION_REUSED"
    (final / "qualification" / SOURCE_PREFLIGHT_COPY_TEMPLATE.format(campaign_id=DEV)).unlink()
    with pytest.raises(ValueError, match="source-preflight-report"):
        cmds._verify_cli_shared_calibration_reuse(final, pre_rep=pre, q_rep=q, campaign_id=FINAL)
