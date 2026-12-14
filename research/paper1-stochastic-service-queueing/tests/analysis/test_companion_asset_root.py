"""D9 (batch plan item 56; reviewer round-16 ruling, Category A): the rows of a companion campaign (top-up, replacement)
are read with that campaign's own asset root, the export's pinned workload inventory ``<campaign>/workload``, not
with the DEV asset root.

R2 run 3 (2026-12-14): each export pins its own ``workload/manifest.json`` in its scenario freeze (DEV ``6fd1cf25...``,
top-up ``7e71357a...``); ``pipeline_v4.topup_rows_v4`` read the top-up rows with the DEV asset root, so coverage gates,
fit-dev and the TRAIN-only report refused ``ASSET_ROOT_NOT_CAMPAIGN_INVENTORY``. The replacement path
(``pipeline_v4.replacement_rows_v4``, ``wp5_gates`` G2, ``wp5_attest`` G6 (c)) used the DEV asset root too.

- (1) top-up and replacement rows: ``campaign_rows.companion_asset_root(<campaign>)``.
- (2) a top-up tree whose asset root differs from DEV, through coverage gates, fit-dev and the TRAIN-only report; the
  same for a replacement tree through fit-dev.
- (3) the DevFit records the ``asset_manifest_sha256`` of every campaign it reads: DEV (``provenance``), replacement
  (``provenance.replacement``), top-up (``provenance.topup``), each its own campaign's.
Synthetic trees; no FINAL data.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import campaign_rows as cr
from analysis.preregistered import coverage_gates_v4 as cg
from analysis.preregistered import train_only_report_v4 as tr
from tests.analysis import v4_wp5_contract_fixture as fx
from tests.analysis.v4_dev_tree_fixture import build_dev_tree
from tests.analysis.v4_replacement_tree_fixture import build_dev_tree_with_replacement
from tests.analysis.v4_topup_tree_fixture import TOPUP_CONFIG, build_topup_campaign, topup_id

RHO092 = ("OPEN-DEV", "RHO092")
K04 = ("CL-MIX1", "K04")


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _pin_own_workload(campaign: Path) -> str:
    """Pin the campaign's own ``workload/manifest.json`` in its scenario freeze, as ``init-campaign`` does (the top-up
    fixture has no scenario freeze: there the DEV root fails on the missing inventory rows instead)."""
    sha = _sha(campaign / "workload" / "manifest.json")
    path = campaign / cr.SCENARIO_FREEZE
    if not path.is_file():
        return sha
    body = json.loads(path.read_text())
    body.setdefault("raw_file_inventory", {})[cr.WORKLOAD_MANIFEST_PIN] = sha
    path.write_text(json.dumps(body))
    return sha


@pytest.fixture(scope="module")
def topup_world(tmp_path_factory):
    root = tmp_path_factory.mktemp("own-root")
    tree = build_dev_tree(root / "tree")
    fx.add_wp5_dev_records(tree.campaign)
    top = build_topup_campaign(root / "topup", tree.assets, [RHO092, K04], merge_into_dev=False)
    for stage, cell in (RHO092, K04):
        fx.add_receipt(top, topup_id(stage, cell), fx.RECEIPT_SCHEMA)
    top_sha = _pin_own_workload(top)
    return tree, top, top_sha


def test_the_top_up_asset_root_is_not_the_dev_one(topup_world):
    tree, top, top_sha = topup_world
    assert top_sha != _sha(tree.assets / "manifest.json")
    dev_inventory = (tree.assets / "workloads" / "measurement-closed-inventory.jsonl").read_text()
    assert topup_id(*RHO092) not in dev_inventory  # the DEV asset root cannot serve the top-up rows
    assert cr.companion_asset_root(top) == top / "workload"


def test_coverage_gates_read_the_top_up_with_its_own_root(topup_world):
    tree, top, top_sha = topup_world
    report = cg.build_coverage_report(tree.campaign, tree.assets, model_id="main7b", topup_campaign_dir=top)
    block = report[pv4.TOPUP_KEY]
    assert block["asset_manifest_sha256"] == top_sha
    assert report["asset_manifest_sha256"] == _sha(tree.assets / "manifest.json")
    assert sorted(block["run_ids_pooled"]) == sorted([topup_id(*RHO092), topup_id(*K04)])


def test_fit_dev_reads_the_top_up_with_its_own_root_and_records_both_digests(topup_world):
    tree, top, top_sha = topup_world
    fit = pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config, topup_campaign_dir=top,
                         topup_campaign_config=TOPUP_CONFIG)
    prov = fit.provenance
    assert prov["asset_manifest_sha256"] == _sha(tree.assets / "manifest.json")
    assert prov[pv4.TOPUP_KEY]["asset_manifest_sha256"] == top_sha
    assert set(prov[pv4.TOPUP_KEY]["run_ids_pooled"]) <= set(prov["train_run_ids"])


def test_the_train_only_report_reads_the_top_up_with_its_own_root(topup_world):
    tree, top, _top_sha = topup_world
    dev, measured, _plans, campaigns = tr.train_rows(tree.campaign, tree.assets, tree.config,
                                                     topup_campaign_dir=top, topup_config=TOPUP_CONFIG)
    top_ids = {topup_id(*RHO092), topup_id(*K04)}
    assert top_ids <= {str(r.run_id) for r in measured}
    assert top_ids <= {str(r["run_id"]) for r in dev.train_kernel}
    assert ("TOPUP", top) in campaigns


def test_a_companion_without_its_own_workload_is_refused(tmp_path):
    with pytest.raises(ValueError, match="COMPANION_ASSET_ROOT_MISSING"):
        cr.companion_asset_root(tmp_path / "nvidia-campaign-v4-dev-topup")


def test_fit_dev_reads_the_replacement_with_its_own_root(tmp_path):
    world = build_dev_tree_with_replacement(tmp_path, merge_into_dev=False)
    rep_sha = _pin_own_workload(world.replacement)
    assert rep_sha != _sha(world.tree.assets / "manifest.json")
    assert world.replacement_run not in (world.tree.assets / "workloads" /
                                         "measurement-closed-inventory.jsonl").read_text()
    fit = pv4.fit_dev_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                         replacement_campaign_dir=world.replacement, replacement_campaign_config=world.config)
    prov = fit.provenance
    assert prov["replacement"]["asset_manifest_sha256"] == rep_sha
    assert prov["asset_manifest_sha256"] == _sha(world.tree.assets / "manifest.json")
    assert prov["replacement"]["replacement_of"] == {world.replacement_run: world.lost_run}
