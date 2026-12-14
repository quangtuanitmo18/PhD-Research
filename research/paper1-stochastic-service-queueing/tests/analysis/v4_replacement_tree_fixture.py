"""A DEV tree with one OPEN-DEV SELECTION run lost to a client timeout and its replacement campaign (batch plan
I3; record 1 of 2026-12-07 §6.1 a; signed note of 2026-12-08 line 1). Built on ``v4_dev_tree_fixture``: the
lost run stays in the DEV ledger as PARTIAL (its bundle on disk, never read), the replacement run (seed 127,
same cell) is a COMPLETE run of ``nvidia-campaign-v4-dev-replacement`` with its own ledger, admission trace,
scenario freeze and ``manifest/replacement-selection.json``; the prompts of both campaigns are in one asset
tree, as the rebuilt release assets hold every campaign (batch plan I6). Synthetic; no FINAL run."""

from __future__ import annotations

import json
import random
import shutil
from dataclasses import dataclass
from pathlib import Path

from tests.analysis.campaign_fixture import RunSpec, build_campaign, rehash_assets
from tests.analysis.v4_dev_tree_fixture import (
    REPO,
    DevTree,
    _patch_bundle,
    _simulate,
    _write_qualification,
    build_dev_tree,
)

REPLACEMENT = "nvidia-campaign-v4-dev-replacement"
REPLACEMENT_CONFIG = REPO / "configs" / f"{REPLACEMENT}.toml"


@dataclass
class ReplacementWorld:
    tree: DevTree
    replacement: Path
    config: Path
    lost_run: str
    replacement_run: str


def build_dev_tree_with_replacement(root: Path, *, cell: str = "RHO075", lost_seed: int = 61,
                                    lost_reason: str = "CLIENT_TIMEOUT_CONFIRMED_STOP",
                                    n_req: int = 30, seed: int = 7, merge_into_dev: bool = True) -> ReplacementWorld:
    tree = build_dev_tree(Path(root) / "tree", n_req=n_req, seed=seed)
    lost = f"nvidia-campaign-v4-dev-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{lost_seed}"
    ledger_path = tree.campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["runs"][lost]["status"] = "PARTIAL"
    ledger["runs"][lost]["reason"] = lost_reason
    ledger_path.write_text(json.dumps(ledger))
    # the DEV config copy init-campaign writes; F13 compares it with the checkout's (reviewer ruling 2026-12-11
    # item 48 (b) (ii))
    shutil.copyfile(REPO / "configs" / "nvidia-campaign-v4-dev.toml",
                    tree.campaign / "manifest" / "nvidia-campaign-v4-dev.toml")

    rho = int(cell[3:]) / 100.0
    rid = f"{REPLACEMENT}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed127"
    attempts, c_adm, timing = _simulate(rid, n_req, rho, "NATURAL_EOS", random.Random(seed + 127), 0.05, False)
    campaign, assets = build_campaign(Path(root) / "replacement", [
        RunSpec(rid, cell, "SELECTION", 127, "NATURAL_EOS", attempts, stage="OPEN-DEV", model_id="main7b")],
        campaign_id=REPLACEMENT)
    _patch_bundle(campaign, rid, c_adm, timing, rho=rho, split="SELECTION")
    _write_qualification(campaign, "main7b")
    (campaign / "manifest" / "replacement-selection.json").write_text(json.dumps({
        "schema": "paper1-v4-replacement-selection-v1",
        "replacements": [{"lost_run_id": lost, "lost_reason": "CLIENT_TIMEOUT_CONFIRMED_STOP", "stage": "OPEN-DEV",
                          "cell_id": cell, "seed": 127, "replacement_run_id": rid}],
    }))
    # the replacement's own asset tree under workload/, as its export carries it (the analysis reads its rows with
    # it, reviewer round-16 ruling item 56); merge_into_dev=False keeps its prompts out of the DEV asset tree
    shutil.copytree(assets, campaign / "workload")
    if merge_into_dev:
        inv = tree.assets / "workloads" / "measurement-closed-inventory.jsonl"
        extra = (assets / "workloads" / "measurement-closed-inventory.jsonl").read_text()
        inv.write_text(inv.read_text() + extra)
        rehash_assets(tree.assets)
    return ReplacementWorld(tree, campaign, REPLACEMENT_CONFIG, lost, rid)
