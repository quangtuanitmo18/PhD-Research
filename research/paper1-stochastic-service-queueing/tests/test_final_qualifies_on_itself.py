"""Record 1 of 2026-12-07 §9: FINAL qualifies on itself (reviewer ruling 2026-12-08, Q5).

- §9.6 / Q5: the legacy ``init-campaign --reuse-calibration-from`` path, which overwrites FINAL's own
  preflight with the source campaign's, is removed for the v4 contract only; v2/v3 are unchanged.
- §9.3 / §9.6: candidate-main of a v4 campaign accepts the campaign's own qualification report only
  (its own contract digest); no DEV digest of a phase map is accepted.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from tests.operator_workflow_fixtures import PREPARE_INPUTS_SCRIPT


def _helper():
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs_i1", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("cid", ["nvidia-campaign-v4-final", "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b"])
def test_legacy_reuse_refused_for_v4(tmp_path: Path, cid: str) -> None:
    mod = _helper()
    source = tmp_path / "dev-campaign"
    (source / "qualification").mkdir(parents=True)
    (source / "qualification" / "preflight-report.json").write_text("{}\n", encoding="utf-8")
    root = tmp_path / "root"
    with pytest.raises(ValueError, match="LEGACY_REUSE_REFUSED_V4"):
        mod.init_campaign(cid, root, tmp_path / "no-workload", reuse_calibration_from=source)
    # refused before anything is created: no campaign directory, no copied preflight
    assert not (root / cid).exists()


def test_legacy_reuse_still_reaches_v2_and_v3_init(tmp_path: Path) -> None:
    """v2/v3 behaviour is unchanged (Q5): the v4 refusal does not fire; init proceeds to its own checks."""
    mod = _helper()
    for cid in ("nvidia-campaign-v2-final", "nvidia-campaign-v3-final"):
        with pytest.raises(Exception) as info:  # any later failure, but not the v4 refusal
            mod.init_campaign(cid, tmp_path / cid, tmp_path / "no-workload",
                              reuse_calibration_from=tmp_path / "missing-source")
        assert "LEGACY_REUSE_REFUSED_V4" not in str(info.value)


def test_candidate_main_v4_accepts_its_own_qualification_digest_only() -> None:
    mod = _helper()
    release = {
        "phase_campaigns": {"DEVELOPMENT": {"contract_sha256": "d" * 64}},
        "phase_campaigns_v3": {"DEVELOPMENT": {"contract_sha256": "e" * 64}},
        "phase_campaigns_v4": {"nvidia-campaign-v4-dev": {"contract_sha256": "f" * 64}},
    }
    assert mod._allowed_qualification_config_digests("nvidia-campaign-v4-final", release, "a" * 64) == {"a" * 64}
    assert mod._allowed_qualification_config_digests("nvidia-campaign-v3-final", release, "a" * 64) == {
        "a" * 64, "e" * 64}
    assert mod._allowed_qualification_config_digests("nvidia-campaign-v2-final", release, "a" * 64) == {
        "a" * 64, "d" * 64}


def test_final_scenario_freeze_uses_dev_rates(tmp_path: Path) -> None:
    """Record 1 §9.3 (C8 unchanged): FINAL's own qualification result never re-derives a rate. A FINAL-start
    capacity report beside the calibration files (a 4 % higher capacity, inside the 5 % stop) leaves the
    FINAL scenario freeze equal to the DEV values, and FINAL's capacity files stay the verbatim DEV copies."""
    import hashlib
    import json

    from paper1 import nvidia_calibration as cal
    from paper1 import nvidia_capacity_qualification as cq
    from tests.v4_three_campaign_fixture import DEV_3B, FINAL, ThreeCampaigns

    camps = ThreeCampaigns(tmp_path)
    camps.build_dev()
    camps.build_dev3b()
    final = camps.build_final()
    dev_freeze = json.loads((camps.dir(DEV_3B) / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    for model_id in ("main7b", "external3b"):
        cap_path = final / "qualification" / f"capacity-{model_id}.json"
        opening = json.loads(cap_path.read_text(encoding="utf-8"))
        lam = float(opening["lambda_cap_hat_rps"])
        entries = [{"replicate": i, "seed": seed, "status": cq.STATUS_RESOLVED, "reason": None,
                    "qualification_completions": 1600, "mu16_rps": 1.04 * lam}
                   for i, seed in enumerate(cq.QUALIFICATION_SEEDS, start=1)]
        opening_two = {**opening, "replicates": [{"seed": s, "mu16_rps": lam} for s in cq.QUALIFICATION_SEEDS]}
        report = cq.build_final_start_check_report(
            model_id=model_id, opening=opening_two, opening_sha256=hashlib.sha256(cap_path.read_bytes()).hexdigest(),
            entries=entries, aggregate=cq.aggregate_replicates(entries, qualification_completions=1600),
            qualification_completions=1600)
        assert report["final_block_may_start"] is True and report["enters_scenario_freeze"] is False
        (final / "qualification" / f"final-start-capacity-{model_id}.json").write_text(
            json.dumps(report, sort_keys=True), encoding="utf-8")
        assert cal.capacity_report_from_dict(opening).lambda_cap_hat == pytest.approx(lam)
    manifest, _freeze = camps.candidate(FINAL)
    assert manifest["scenario_freeze"]["capacities_rps"] == dev_freeze["capacities_rps"]
