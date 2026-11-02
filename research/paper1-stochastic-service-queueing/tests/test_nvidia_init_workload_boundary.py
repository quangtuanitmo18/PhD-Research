"""An existing but incomplete workload must not produce a successful phase init."""

import importlib.util
from pathlib import Path

import pytest


@pytest.mark.parametrize("campaign_json", [None, "{broken", "{}", '{"campaign_id": null}'])
def test_init_rejects_existing_workload_without_campaign_identity(tmp_path, campaign_json):
    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "init_boundary_helper", repo / "environment/nvidia/prepare-operator-inputs.py"
    )
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    source = tmp_path / "incomplete"
    source.mkdir()
    sentinel = source / "keep.txt"
    sentinel.write_text("do not overwrite", encoding="utf-8")
    if campaign_json is not None:
        (source / "workloads").mkdir()
        (source / "workloads/campaign.json").write_text(campaign_json, encoding="utf-8")
    root = tmp_path / "campaigns"
    with pytest.raises(ValueError, match="workload.*campaign identity"):
        helper.init_campaign(
            campaign_id="nvidia-campaign-v2-pilot", root=root, workload_root=source,
            release_path=repo / "environment/nvidia/release.json",
        )
    assert sentinel.read_text(encoding="utf-8") == "do not overwrite"
    assert not (root / "nvidia-campaign-v2-pilot/manifest/runtime-config.json").exists()
