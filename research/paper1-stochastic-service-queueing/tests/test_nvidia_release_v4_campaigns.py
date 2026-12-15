"""P5 of the release / pod reading: the five campaign v4 configs are release sources, the
descriptor binds them in ``phase_campaigns_v4`` (keyed by campaign id), and the attempt counts of
the ``workload_assets_v2`` block are those of the campaigns the shipped tree serves."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper1 import nvidia_release as rel
from paper1.nvidia_contract import V4_CAMPAIGNS, V4_PILOT_CAMPAIGN_ID, expand_runs, load_campaign
from tests.test_nvidia_init_campaign_v4 import ASSETS, _v4_bundle
from tests.test_nvidia_release_v2 import RELEASE_JSON, ROOT, _tampered_release

IDS = rel.V4_RELEASE_CAMPAIGNS


def test_the_release_campaigns_are_the_contract_s_v4_campaigns() -> None:
    # 5 -> 6: the DR-4 §5 top-up campaign (Plan A1 Task 9; sample-size record 2026-12-04 §6A.4)
    # 6 -> 7: the replacement campaign of signed record 1 of 2026-12-07 §6.1 (a) (batch plan I3, which names
    # V4_RELEASE_CAMPAIGNS; reviewer ruling 2026-12-08)
    assert set(IDS) == {*V4_CAMPAIGNS, V4_PILOT_CAMPAIGN_ID} and len(IDS) == 7
    for campaign_id in IDS:
        assert f"configs/{campaign_id}.toml" in rel.REQUIRED_RELEASE_SOURCE_FILES


def test_descriptor_binds_every_v4_config() -> None:
    payload = json.loads(RELEASE_JSON.read_bytes())
    block = payload["phase_campaigns_v4"]
    assert sorted(block) == sorted(IDS)
    for campaign_id, entry in block.items():
        config = load_campaign(ROOT / "configs" / f"{campaign_id}.toml")
        assert entry == {
            "campaign_id": campaign_id,
            "contract_path": f"configs/{campaign_id}.toml",
            "contract_sha256": payload["file_digests"][f"configs/{campaign_id}.toml"],
            "contract_mode": config.resolved_contract_mode.value,
            "schema_version": "1.3.0",
            "runs": len(expand_runs(config)),
        }
    assert block["nvidia-campaign-v4-main"]["runs"] == 122  # G1 2026-12-15: 112 -> 122 per signed record 1 (2026-12-07-paper1-pre-release-campaign-amendment.md:123); was 112 per sample-size record 2026-12-04 §2
    assert block["nvidia-campaign-v4-pilot"]["runs"] == 26
    assert block["nvidia-campaign-v4-pilot"]["contract_mode"] == "PILOT_ONLY"
    assert rel.verify_release_descriptor(RELEASE_JSON, repo_root=ROOT).descriptor_verified


def _errors(tmp_path: Path, edit) -> tuple[str, ...]:
    report = rel.verify_release_descriptor(_tampered_release(tmp_path, edit), repo_root=ROOT)
    assert not report.descriptor_verified
    return report.errors


def test_verification_of_the_v4_block(tmp_path: Path) -> None:
    pilot = "nvidia-campaign-v4-pilot"
    assert "MISSING_PHASE_CAMPAIGNS_V4" in _errors(tmp_path / "a", lambda p: p.pop("phase_campaigns_v4"))
    assert f"MISSING_PHASE_CAMPAIGN_V4:{pilot}" in _errors(
        tmp_path / "b", lambda p: p["phase_campaigns_v4"].pop(pilot))
    assert "UNEXPECTED_PHASE_CAMPAIGN_V4:nvidia-campaign-v4-extra" in _errors(
        tmp_path / "c", lambda p: p["phase_campaigns_v4"].update(
            {"nvidia-campaign-v4-extra": dict(p["phase_campaigns_v4"][pilot])}))
    assert f"PHASE_CAMPAIGN_V4_SHA256_MISMATCH:{pilot}" in _errors(
        tmp_path / "d", lambda p: p["phase_campaigns_v4"][pilot].update(contract_sha256="0" * 64))
    assert f"PHASE_CAMPAIGN_V4_SHA256_MISMATCH:{pilot}" in _errors(
        tmp_path / "e", lambda p: p["phase_campaigns_v4"][pilot].update(
            contract_path="configs/nvidia-campaign-v4-dev.toml"))
    assert f"PHASE_CAMPAIGN_V4_ID_MISMATCH:{pilot}" in _errors(
        tmp_path / "f", lambda p: p["phase_campaigns_v4"][pilot].update(schema_version="1.2.0"))


def test_a_changed_v4_config_no_longer_matches_the_descriptor(tmp_path: Path) -> None:
    def edit(payload: dict) -> None:
        payload["file_digests"]["configs/nvidia-campaign-v4-pilot.toml"] = "0" * 64

    report = rel.verify_release_descriptor(_tampered_release(tmp_path, edit), repo_root=ROOT)
    assert not report.descriptor_verified
    assert "configs/nvidia-campaign-v4-pilot.toml" in report.mismatched_files


def test_the_v4_configs_are_staged_into_the_image_context(tmp_path: Path) -> None:
    staged = tmp_path / "ctx"
    rel.stage_docker_build_context(repo_root=ROOT, stage_dir=staged)
    for campaign_id in IDS:
        source = ROOT / "configs" / f"{campaign_id}.toml"
        assert (staged / "configs" / f"{campaign_id}.toml").read_bytes() == source.read_bytes()


@pytest.fixture(scope="module")
def v4_tree(tmp_path_factory) -> Path:
    bundle, _counts = _v4_bundle(tmp_path_factory.mktemp("v4-tree"))
    return bundle / ASSETS / "manifest.json"


def test_attempt_counts_follow_the_generation_of_the_shipped_tree(v4_tree: Path) -> None:
    v4_block = rel.expected_workload_assets_v2_block(ROOT, v4_tree)
    assert v4_block["status"] == "ASSETS_BUILT"
    assert sorted(v4_block["attempt_counts"]) == sorted(IDS)
    runs = expand_runs(load_campaign(ROOT / "configs/nvidia-campaign-v4-pilot.toml"))
    assert v4_block["attempt_counts"]["nvidia-campaign-v4-pilot"]["MEASUREMENT"] == sum(
        r.attempt_budget for r in runs)
    # the placeholder (today's release) and a v3 tree keep the v3 campaigns
    placeholder = rel.expected_workload_assets_v2_block(ROOT, ROOT / rel.WORKLOAD_ASSETS_V2_MANIFEST)
    if placeholder["status"] == "AWAITING_SLICE":
        assert sorted(placeholder["attempt_counts"]) == sorted(i for _p, i in rel.V3_PHASE_CAMPAIGNS)


# release cut for the signed uniform-cap amendment (2026-11-25): 93 -> 98, five new modules
def test_the_release_tracks_104_files_and_the_added_ones_are_named() -> None:
    """87 -> 92 (signed 2026-11-16, precedent R18): the five v4 configs. 92 -> 93 (signed
    2026-11-20, same procedure): the rehearsal module. 93 -> 98 (release cut for the signed
    uniform-cap amendment, 2026-11-25): the five src/paper1 modules created on that branch,
    which tracked modules import. 98 -> 99 (release re-cut for the signed D4 note, 2026-11-30):
    the budget writer module, which nvidia_runtime imports. 99 -> 102 (INTERIM (Q9) re-sync of batch plan (iii),
    2026-12-09): the replacement config (I3, ff639a9), the top-up config and the signed E3 sizes record (I4, 8a08c77).
    102 -> 104 (same INTERIM (Q9) re-sync, batch plan Q43 finding 1): nvidia_spool.py and nvidia_replacement.py,
    which tracked modules import.
    The count is asserted together with the files that were
    added, so that the number cannot change without naming the files."""
    added = [
        "configs/nvidia-campaign-v4-dev-3b.toml",
        "configs/nvidia-campaign-v4-dev-replacement.toml",
        "configs/nvidia-campaign-v4-dev-topup.toml",
        "configs/nvidia-campaign-v4-dev.toml",
        "configs/nvidia-campaign-v4-e3-final-sizes.json",
        "configs/nvidia-campaign-v4-final.toml",
        "configs/nvidia-campaign-v4-main.toml",
        "configs/nvidia-campaign-v4-pilot.toml",
    ]
    added_2026_11_20 = ["src/paper1/nvidia_rehearsal.py"]
    # release cut for the signed uniform-cap amendment (2026-11-25)
    added_2026_11_25 = [
        "src/paper1/generation_evidence.py",
        "src/paper1/nvidia_capacity_cl.py",
        "src/paper1/nvidia_capacity_qualification.py",
        "src/paper1/nvidia_feasibility.py",
        "src/paper1/nvidia_timing_prior.py",
    ]
    # release re-cut for the signed D4 note (2026-11-30)
    added_2026_11_30 = ["src/paper1/budget_writer.py"]
    # INTERIM (Q9) re-sync 2026-12-09 (batch plan Q43 finding 1)
    added_2026_12_09 = ["src/paper1/nvidia_replacement.py", "src/paper1/nvidia_spool.py"]
    tracked = json.loads(RELEASE_JSON.read_bytes())["file_digests"]
    # release re-cut for the signed D4 note (2026-11-30)
    assert len(tracked) == len(rel.REQUIRED_RELEASE_SOURCE_FILES) == 104  # INTERIM (Q9) 2026-12-09: 104 = 102 + nvidia_spool.py and nvidia_replacement.py (batch plan Q43 finding 1); was 102 (was 99)
    assert sorted(set(tracked)) == sorted(rel.REQUIRED_RELEASE_SOURCE_FILES)
    assert sorted(p for p in tracked if "campaign-v4" in p) == added
    assert [p for p in tracked if p in added_2026_11_20] == added_2026_11_20
    assert sorted(p for p in tracked if p in added_2026_11_25) == added_2026_11_25
    assert [p for p in tracked if p in added_2026_11_30] == added_2026_11_30
    assert sorted(p for p in tracked if p in added_2026_12_09) == added_2026_12_09
    before = [
        p
        for p in rel.REQUIRED_RELEASE_SOURCE_FILES
        if p not in added
        and p not in added_2026_11_20
        and p not in added_2026_11_25
        and p not in added_2026_11_30
        and p not in added_2026_12_09
    ]
    assert len(before) == 87 and not any("v4" in p for p in before)
