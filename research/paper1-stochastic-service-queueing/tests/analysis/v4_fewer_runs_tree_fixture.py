"""DEV trees where a lost OPEN-DEV SELECTION run of main7b ends without a completed replacement (F13; signed
FEWER_SELECTION_RUNS record of 2026-12-09 §1.1). Built on ``v4_replacement_tree_fixture``: the DEV ledger keeps
the lost run PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP, and the replacement campaign ends in one of the record's
cases: the replacement is itself lost (its ledger entry PARTIAL), or the replacement's 5 % start check stops the
collection (``qualification/replacement-start-capacity-main7b.json`` with ``replacement_collect_may_start``
false, no replacement ledger). The seeds-used-up case needs no rows (``ledger_only_world``). Synthetic; no FINAL."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from tests.analysis.v4_dev_tree_fixture import REPO
from tests.analysis.v4_replacement_tree_fixture import (
    ReplacementWorld,
    build_dev_tree_with_replacement,
)

DEV = "nvidia-campaign-v4-dev"
REPL = "nvidia-campaign-v4-dev-replacement"
START_REPORT = "qualification/replacement-start-capacity-main7b.json"
START_SCHEMA = "paper1-nvidia-replacement-start-capacity-v1"


def lost_id(cell: str, seed: int) -> str:
    return f"{DEV}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


def repl_id(cell: str, seed: int) -> str:
    return f"{REPL}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


def _rewrite(path: Path, edit) -> None:
    body = json.loads(path.read_text())
    edit(body)
    path.write_text(json.dumps(body))


def build_replacement_lost(root: Path, **kw) -> ReplacementWorld:
    """The replacement (seed 127) is itself lost: PARTIAL in the replacement ledger (record §1.1 first case)."""
    world = build_dev_tree_with_replacement(root, **kw)

    def lose(body):
        body["runs"][world.replacement_run]["status"] = "PARTIAL"
        body["runs"][world.replacement_run]["reason"] = "CLIENT_TIMEOUT_CONFIRMED_STOP"

    _rewrite(world.replacement / "manifest" / "campaign-ledger.json", lose)
    return world


def build_start_stop(root: Path, **kw) -> ReplacementWorld:
    """The replacement's 5 % start check stops the collection: no replacement ledger, the start-check report
    says ``replacement_collect_may_start`` = false (record §1.1 third case)."""
    world = build_dev_tree_with_replacement(root, **kw)
    (world.replacement / "manifest" / "campaign-ledger.json").unlink()
    write_start_report(world.replacement, may_start=False)
    return world


def write_start_report(campaign: Path, *, may_start: bool) -> None:
    path = Path(campaign) / START_REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "schema": START_SCHEMA, "model_id": "main7b", "campaign_role": "REPLACEMENT",
        "replacement_collect_may_start": may_start, "ratio": 0.93 if not may_start else 0.99,
        "decision": "REPLACEMENT_START_NOT_COLLECTED" if not may_start else "FINAL_START_CONTINUE",
        "reason": "REPLACEMENT_START_STOP: ratio below 0.95" if not may_start else None,
    }))


def write_dev_config_copy(campaign: Path) -> None:
    """The DEV config copy init-campaign writes into a DEV campaign (``manifest/nvidia-campaign-v4-dev.toml``), which
    F13 compares with the checkout's config (reviewer ruling 2026-12-11 item 48 (b) (ii))."""
    shutil.copyfile(REPO / "configs" / f"{DEV}.toml", Path(campaign) / "manifest" / f"{DEV}.toml")


def ledger_only_world(root: Path, *, lost: dict[str, tuple[str, str]], selection: list[tuple[str, int]],
                      replacement_status: dict[str, tuple[str, str | None]] | None = None,
                      start_may: bool | None = None, replacement_ledger: bool = True) -> tuple[Path, Path]:
    """(DEV campaign dir, replacement campaign dir) holding only the files the lost-run chain reads: the DEV
    ledger (every OPEN-DEV SELECTION run of main7b COMPLETE except ``lost``: run id -> (status, reason)), the
    replacement selection (``selection``: (lost run id, seed) in order), the replacement ledger
    (``replacement_status``: replacement run id -> (status, reason)) and the start-check report."""
    from paper1.nvidia_commands import replaceable_dev_runs

    dev, rep = Path(root) / "dev", Path(root) / "rep"
    (dev / "manifest").mkdir(parents=True)
    (rep / "manifest").mkdir(parents=True)
    runs = {}
    for rid in replaceable_dev_runs():
        status, reason = lost.get(rid, ("COMPLETE", None))
        runs[rid] = {"status": status, "reason": reason, "attempts": [{}]}
    (dev / "manifest" / "campaign-ledger.json").write_text(json.dumps({"runs": runs}))
    write_dev_config_copy(dev)
    entries = []
    for lost_run, seed in selection:
        cell = lost_run.split("-OPEN-DEV-")[1].split("-")[0]
        entries.append({"lost_run_id": lost_run, "lost_reason": "CLIENT_TIMEOUT_CONFIRMED_STOP", "stage": "OPEN-DEV",
                        "cell_id": cell, "seed": seed, "replacement_run_id": repl_id(cell, seed)})
    (rep / "manifest" / "replacement-selection.json").write_text(json.dumps(
        {"schema": "paper1-v4-replacement-selection-v1", "replacements": entries}))
    if replacement_ledger:
        rruns = {rid: {"status": st, "reason": rs} for rid, (st, rs) in (replacement_status or {}).items()}
        (rep / "manifest" / "campaign-ledger.json").write_text(json.dumps({"runs": rruns}))
    if start_may is not None:
        write_start_report(rep, may_start=start_may)
    return dev, rep
