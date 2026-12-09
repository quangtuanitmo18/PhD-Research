"""P6 of the release / pod reading: ``init-campaign`` for campaign v4 (label-free tree, manifest
2.2.0). A v4 campaign is rebuilt on the pod from the shipped slice and must reproduce the shipped
tree; a campaign whose id or config says v4 is never initialised from a copied workload."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

from paper1.nvidia_release import WORKLOAD_ASSETS_V2_DIR
from tests.test_nvidia_release_v2 import PLACEHOLDER, TOKENIZER_DIRS, _v3_bundle
from tests.test_nvidia_workload_v4 import SliceCountTokenizer, _slice_counts, label_free_slice


# pass 2e T1: init-campaign v4 derives source manifests (note D5)
@pytest.fixture(autouse=True)
def _pinned_installed_vllm(monkeypatch):
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    install_pinned_vllm_probe(monkeypatch)


ROOT = Path(__file__).resolve().parents[1]
MAIN, PILOT, DEV = "nvidia-campaign-v4-main", "nvidia-campaign-v4-pilot", "nvidia-campaign-v4-dev"
# The release's workload tree (INTERIM (Q9) re-sync, batch plan I6: follows nvidia_release, was a literal path).
ASSETS = WORKLOAD_ASSETS_V2_DIR


def _helper():
    spec = importlib.util.spec_from_file_location(
        "init_v4_helper", ROOT / "environment/nvidia/prepare-operator-inputs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _v4_bundle(tmp_path: Path, *, built_from: str | None = MAIN) -> tuple[Path, dict]:
    """A minimal bundle with the v4 configs, synthetic tokenizer dirs and release-assets-v2 built
    (as pass 2 does) from ``built_from`` and a synthetic label-free slice; None = placeholder."""
    from paper1.nvidia_commands import build_release_assets_v3

    bundle = Path(os.path.realpath(tmp_path)) / "bundle"
    (bundle / "configs").mkdir(parents=True)
    for path in sorted((ROOT / "configs").glob("nvidia-campaign-v4-*.toml")):
        shutil.copy2(path, bundle / "configs")
    shutil.copy2(ROOT / "configs/nvidia-campaign-v3-pilot.toml", bundle / "configs")
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy2(ROOT / name, bundle / name)
    (bundle / "environment/nvidia").mkdir(parents=True)
    (bundle / "environment/nvidia/release.json").write_text("{}\n", encoding="utf-8")
    for name in TOKENIZER_DIRS:
        tok = bundle / "inputs/upstream" / name
        tok.mkdir(parents=True)
        (tok / "tokenizer.json").write_bytes(b'{"fixture":true}\n')
        (tok / "LICENSE").write_bytes(b"Synthetic fixture license; not a model license.\n")
        shutil.copy2(ROOT / "inputs/upstream" / name / "REVISION", tok / "REVISION")
    assets = bundle / ASSETS
    assets.mkdir()
    (assets / "manifest.json").write_text(json.dumps(PLACEHOLDER), encoding="utf-8")
    source_slice = label_free_slice(bundle / "slices")
    counts = _slice_counts(source_slice)
    if built_from is None:
        shutil.copytree(source_slice, assets / "slice")
    else:
        tokenizer = SliceCountTokenizer(counts)
        build_release_assets_v3(
            config_path=bundle / f"configs/{built_from}.toml", slice_dir=source_slice,
            snapshot_dirs={"main7b": bundle / "inputs/upstream" / TOKENIZER_DIRS[0],
                           "external3b": bundle / "inputs/upstream" / TOKENIZER_DIRS[1]},
            out_dir=assets, synthetic_tokenizers={"main7b": tokenizer, "external3b": tokenizer},
            source_root=bundle,
        )
    return bundle, counts


def _init(helper, bundle: Path, counts: dict, campaign_id: str, workload_root: Path | None = None, **kwargs):
    tokenizer = SliceCountTokenizer(counts)
    return helper.init_campaign(
        campaign_id=campaign_id, root=bundle / "campaigns",
        workload_root=workload_root if workload_root is not None else bundle / "absent-workload",
        release_path=bundle / "environment/nvidia/release.json",
        synthetic_tokenizers={"main7b": tokenizer, "external3b": tokenizer}, **kwargs,
    )


def _manifest(bundle: Path, campaign_id: str) -> dict:
    return json.loads((bundle / "campaigns" / campaign_id / "workload/manifest.json").read_bytes())


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return _v4_bundle(tmp_path_factory.mktemp("v4-bundle"))


@pytest.mark.parametrize("campaign_id", [PILOT, DEV, MAIN])
def test_a_v4_campaign_is_rebuilt_from_the_shipped_slice_and_reproduces_the_tree(built, tmp_path, campaign_id):
    source, counts = built
    bundle = tmp_path / "bundle"
    shutil.copytree(source, bundle)
    helper = _helper()
    shipped = json.loads((bundle / ASSETS / "manifest.json").read_bytes())
    assert shipped["schema_version"] == "2.2.0" and shipped["slice_mode"] == "LABEL_FREE"
    # the workload root argument is not used for a v4 campaign: even the shipped tree is rebuilt
    _init(helper, bundle, counts, campaign_id, workload_root=bundle / ASSETS)
    rebuilt = _manifest(bundle, campaign_id)
    for key in helper._V4_REPRODUCED_KEYS:
        assert rebuilt[key] == shipped[key], key
    campaign = json.loads((bundle / "campaigns" / campaign_id / "workload/workloads/campaign.json").read_bytes())
    assert campaign["campaign_id"] == campaign_id
    same = campaign_id == MAIN
    for rel in helper._V3_INVENTORY_FILES:  # inventories are the campaign's own
        assert (rebuilt["files"][rel] == shipped["files"][rel]) is same, rel


def test_a_pod_build_that_differs_from_the_shipped_tree_is_refused_and_removed(built, tmp_path):
    source, counts = built
    helper = _helper()
    for key, value in (("prompt_bank_v2_sha256", "0" * 64), ("empty_bins", ["64"]), ("slice_mode", "LABELLED")):
        bundle = tmp_path / key / "bundle"
        shutil.copytree(source, bundle)
        manifest_path = bundle / ASSETS / "manifest.json"
        shipped = json.loads(manifest_path.read_bytes())
        shipped[key] = value
        manifest_path.write_text(json.dumps(shipped), encoding="utf-8")
        with pytest.raises(ValueError, match="does not reproduce the shipped") as info:
            _init(helper, bundle, counts, PILOT)
        assert key in str(info.value)
        assert not (bundle / "campaigns" / PILOT / "workload").exists()
    # the inventories are compared for the campaign the tree was built from
    bundle = tmp_path / "inventory" / "bundle"
    shutil.copytree(source, bundle)
    manifest_path = bundle / ASSETS / "manifest.json"
    shipped = json.loads(manifest_path.read_bytes())
    shipped["files"]["workloads/measurement-open-skeleton.jsonl"] = "0" * 64
    manifest_path.write_text(json.dumps(shipped), encoding="utf-8")
    with pytest.raises(ValueError, match="measurement-open-skeleton.jsonl"):
        _init(helper, bundle, counts, MAIN)
    _init(helper, bundle, counts, PILOT)  # another campaign has other inventories: not compared


def test_a_changed_shipped_slice_is_refused(built, tmp_path):
    source, counts = built
    bundle = tmp_path / "bundle"
    shutil.copytree(source, bundle)
    served = bundle / ASSETS / "slice/slice-manifest.json"
    served.write_bytes(served.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="slice_bindings.slice_manifest_sha256"):
        _init(_helper(), bundle, counts, PILOT)


def test_v4_needs_the_built_tree_not_the_placeholder(tmp_path):
    bundle, counts = _v4_bundle(tmp_path, built_from=None)
    with pytest.raises(ValueError, match="AWAITING_SLICE placeholder blocks every v4 run"):
        _init(_helper(), bundle, counts, PILOT)
    assert not (bundle / "campaigns" / PILOT / "workload/workloads").exists()


def test_an_unknown_or_mislabelled_v4_campaign_never_reaches_the_copy_branch(built, tmp_path):
    source, counts = built
    bundle = tmp_path / "bundle"
    shutil.copytree(source, bundle)
    helper = _helper()
    copied = bundle / ASSETS  # a complete, valid tree that the copy branch would accept
    # an id that looks like v4 but is not a campaign of the contract
    with pytest.raises(ValueError, match="is not a campaign v4 of the contract"):
        _init(helper, bundle, counts, "nvidia-campaign-v4-extra", workload_root=copied)
    # an older-looking id with a schema 1.3.0 config
    with pytest.raises(ValueError, match="schema 1.3.0 campaign is never initialised from a copied workload"):
        _init(helper, bundle, counts, "p1-nv-20261116T000000Z-pilot", workload_root=copied,
              campaign_config_path=bundle / f"configs/{PILOT}.toml")
    # a known v4 id without its config, and with the config of another campaign
    (bundle / f"configs/{DEV}.toml").unlink()
    with pytest.raises(ValueError, match=f"no campaign config configs/{DEV}.toml"):
        _init(helper, bundle, counts, DEV, workload_root=copied)
    with pytest.raises(ValueError, match="its config has schema"):
        _init(helper, bundle, counts, DEV, workload_root=copied,
              campaign_config_path=bundle / f"configs/{PILOT}.toml")
    with pytest.raises(ValueError, match="its config has schema"):
        _init(helper, bundle, counts, DEV, workload_root=copied,
              campaign_config_path=bundle / "configs/nvidia-campaign-v3-pilot.toml")
    for campaign_id in ("nvidia-campaign-v4-extra", "p1-nv-20261116T000000Z-pilot", DEV):
        assert not (bundle / "campaigns" / campaign_id / "workload/manifest.json").exists()


def test_one_shipped_tree_serves_one_generation(built, tmp_path):
    source, counts = built
    helper = _helper()
    bundle = tmp_path / "v4tree" / "bundle"
    shutil.copytree(source, bundle)
    with pytest.raises(ValueError, match="refusing v3 campaign nvidia-campaign-v3-pilot: the shipped"):
        _init(helper, bundle, counts, "nvidia-campaign-v3-pilot")
    v3_bundle, v3_counts = _v3_bundle(tmp_path / "v3tree", mode="built")
    for path in sorted((ROOT / "configs").glob("nvidia-campaign-v4-*.toml")):
        shutil.copy2(path, v3_bundle / "configs")
    with pytest.raises(ValueError, match=f"refusing v4 campaign {PILOT}: the shipped"):
        _init(helper, v3_bundle, v3_counts, PILOT)
