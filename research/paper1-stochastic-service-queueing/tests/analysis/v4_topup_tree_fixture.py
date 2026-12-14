"""A DR-4 §5 top-up campaign beside a v4 DEV tree (reviewer ruling 2026-12-09 Q41; signed clarification note of
2026-12-08 lines 2 and 7). Built on ``v4_dev_tree_fixture``: COMPLETE seed-113 TRAIN runs of
``nvidia-campaign-v4-dev-topup`` with the real run ids of ``configs/nvidia-campaign-v4-dev-topup.toml``, request rows
with C_adm from the simulated K-slot engine, an admission-trace sidecar per run, ``manifest/topup-selection.json``
(the cells run, each with the gate it was collected for) and the campaign's own start-check report per topped-up
model (``qualification/topup-start-capacity-<model>.json``, note line 7). The prompts go into the DEV asset tree, as
the rebuilt release assets hold every campaign (batch plan I6). Synthetic; no FINAL run."""

from __future__ import annotations

import json
import random
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path

from tests.analysis.campaign_fixture import RunSpec, build_campaign, rehash_assets
from tests.analysis.v4_dev_tree_fixture import REPO, _patch_bundle, _simulate

TOPUP = "nvidia-campaign-v4-dev-topup"
TOPUP_CONFIG = REPO / "configs" / f"{TOPUP}.toml"
GATE_BY_STAGE = {"CL-MIX1": "R2.6", "OPEN-DEV": "C_ADM", "CL-MIX1-3B": "R2.6", "OPEN-DEV-3B": "C_ADM"}
MODEL_OF_STAGE = {"CL-MIX1": "main7b", "OPEN-DEV": "main7b", "CL-MIX1-3B": "external3b", "OPEN-DEV-3B": "external3b"}
SELECTION_SCHEMA = "paper1-v4-topup-selection-v1"
START_SCHEMA = "paper1-nvidia-topup-start-capacity-v1"


def topup_id(stage: str, cell: str) -> str:
    return f"{TOPUP}-{MODEL_OF_STAGE[stage]}-{stage}-{cell}-NATURAL_EOS-seed113"


def start_report_path(campaign: Path, model_id: str) -> Path:
    return campaign / "qualification" / f"topup-start-capacity-{model_id}.json"


def write_start_report(campaign: Path, model_id: str, cells: Sequence[tuple[str, str]], *, may_start: bool = True) -> None:
    """The top-up's own start check of one model (shape of ``build_topup_start_check_report``)."""
    status = "TOPUP_MAY_COLLECT" if may_start else "GATE_STAYS_FAILED"
    body = {"schema": START_SCHEMA, "campaign_role": "TOPUP", "model_id": model_id,
            "topup_collect_may_start": may_start, "ratio": 1.0 if may_start else 1.08,
            "decision": "CONTINUE" if may_start else "TOPUP_NOT_COLLECTED", "gate_status": status,
            "reason": None if may_start else "TOPUP_START_RATIO_ABOVE_5_PERCENT",
            "gates": [{"gate": GATE_BY_STAGE[s], "stage": s, "cell_id": c, "status": status} for s, c in cells]}
    path = start_report_path(campaign, model_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body))


def build_topup_campaign(
    root: Path, dev_assets: Path, cells: Sequence[tuple[str, str]], *, n_req: int = 30,
    n_req_by_cell: Mapping[tuple[str, str], int] | None = None, burst: bool = False, seed: int = 113,
    statuses: Mapping[str, tuple[str, str | None]] | None = None, may_start: Mapping[str, bool] | None = None,
    selection: Sequence[tuple[str, str]] | None = None, merge_into_dev: bool = True,
) -> Path:
    """The top-up campaign of ``cells`` ((stage, cell_id)); returns its directory. ``burst``: OPEN-DEV runs admit in
    bursts of K (every C_adm level once per burst); ``statuses``: run id -> (ledger status, reason);
    ``may_start``: model -> ``topup_collect_may_start`` (default True for every topped-up model); ``selection``:
    the cells named in the selection file (default ``cells``). The campaign carries its own asset tree under
    ``workload/`` (as an export does; the analysis reads its rows with it, reviewer round-16 ruling item 56);
    ``merge_into_dev=False`` keeps its prompts out of the DEV asset tree."""
    from analysis.adapter.common import run_plans

    plans = run_plans(TOPUP_CONFIG)
    specs, sims = [], {}
    for k, (stage, cell) in enumerate(cells):
        rid = topup_id(stage, cell)
        plan = plans[rid]
        rho = None if plan.rho_nominal is None else float(plan.rho_nominal)
        sequential = cell == "K01"
        count = (n_req_by_cell or {}).get((stage, cell), n_req)
        attempts, c_adm, timing = _simulate(rid, count, rho, "NATURAL_EOS", random.Random(seed + k), 0.05,
                                            sequential, burst and stage.startswith("OPEN-DEV"))
        specs.append(RunSpec(rid, cell, "TRAIN", 113, "NATURAL_EOS", attempts, stage=stage,
                             model_id=MODEL_OF_STAGE[stage]))
        sims[rid] = (c_adm, timing, rho)
    campaign, assets = build_campaign(Path(root), specs, campaign_id=TOPUP)
    for rid, (c_adm, timing, rho) in sims.items():
        _patch_bundle(campaign, rid, c_adm, timing, rho=rho, split="TRAIN")
    named = list(cells if selection is None else selection)
    (campaign / "manifest" / "topup-selection.json").write_text(json.dumps({
        "schema": SELECTION_SCHEMA,
        "cells": [{"stage": s, "cell_id": c, "gate": GATE_BY_STAGE[s]} for s, c in named]}))
    for model in sorted({MODEL_OF_STAGE[s] for s, _c in named}):
        mine = [(s, c) for s, c in named if MODEL_OF_STAGE[s] == model]
        write_start_report(campaign, model, mine, may_start=(may_start or {}).get(model, True))
    if statuses:
        path = campaign / "manifest" / "campaign-ledger.json"
        ledger = json.loads(path.read_text())
        for rid, (status, reason) in statuses.items():
            ledger["runs"][rid]["status"], ledger["runs"][rid]["reason"] = status, reason
        path.write_text(json.dumps(ledger))
    shutil.copytree(assets, campaign / "workload")
    if merge_into_dev:
        inv = Path(dev_assets) / "workloads" / "measurement-closed-inventory.jsonl"
        inv.write_text(inv.read_text() + (assets / "workloads" / "measurement-closed-inventory.jsonl").read_text())
        rehash_assets(Path(dev_assets))
    return campaign
