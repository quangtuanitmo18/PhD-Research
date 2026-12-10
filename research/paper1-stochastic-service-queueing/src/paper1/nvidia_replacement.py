"""The replacement rule for lost OPEN-DEV SELECTION runs of the 7B DEV campaign (signed record 1 of 2026-12-07
§6.1 (a); signed clarification note of 2026-12-08 line 1; reviewer rulings 2026-12-08 and 2026-12-09 Q35).

Pure functions and constants shared by the pod-side commands (``paper1.nvidia_commands`` re-imports every name
here) and the v4 analysis (``analysis/main/pipeline_v4.py``, F13). Moved out of ``nvidia_commands`` by reviewer
ruling 2026-12-09 Q42/Q43 so the analysis code hash can cover this rule without covering the pod-side command
module. This module must never import ``paper1.nvidia_commands`` (top level, lazily or transitively); it may
depend on ``paper1.nvidia_contract`` and ``paper1.nvidia_campaign``, and (reviewer ruling 2026-12-10 Q44) on
``paper1.nvidia_release.release_root`` for the release tree.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

V4_DEV_CAMPAIGN_ID = "nvidia-campaign-v4-dev"
V4_FINAL_CAMPAIGN_ID = "nvidia-campaign-v4-final"
REPLACEMENT_LOSS_REASON = "CLIENT_TIMEOUT_CONFIRMED_STOP"
REPLACEMENT_LOST_ACCEPTED = "REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS"
_DEV_RUN_PENDING = frozenset({"PLANNED_NOT_STARTED", "STARTED"})


def l5_rerun_still_due(entry: object) -> bool:
    """Run-limits record L5 (signed 2026-11-25): a DEV ledger entry whose rerun is still due, i.e. a FAILED run whose
    reason is rerun automatically (``RERUN_AUTOMATIC_REASONS``) with fewer than ``MAX_ATTEMPTS`` attempts (a run
    without ``attempts`` has one). The predicate of I3's "DEV complete" rule (``v4_dev_complete_refusal``); the WP5
    G2 reads it too (reviewer ruling 2026-12-10 Q45 (d): a TRAIN run is lost only when no L5 rerun is still due)."""
    from paper1.nvidia_campaign import MAX_ATTEMPTS, RERUN_AUTOMATIC_REASONS

    return (isinstance(entry, Mapping) and entry.get("status") == "FAILED"
            and entry.get("reason") in RERUN_AUTOMATIC_REASONS
            and (len(entry["attempts"]) if isinstance(entry.get("attempts"), list) else 1) < MAX_ATTEMPTS)


def v4_dev_complete_refusal(dev_runs: Mapping[str, Any]) -> str | None:
    """None when the DEV campaign is complete: no run planned or started, and no run-limits L5 rerun still due
    (``l5_rerun_still_due``). Moved from ``nvidia_commands`` (re-imported there) by reviewer ruling 2026-12-10 Q45 (d),
    as Q42/Q43 moved the rest of the replacement rule, so the analysis code hash covers the definition G2 reuses."""
    pending = sorted(str(k) for k, e in dev_runs.items() if not isinstance(e, Mapping) or e.get("status") in _DEV_RUN_PENDING)
    rerun_due = sorted(str(k) for k, e in dev_runs.items() if l5_rerun_still_due(e))
    if pending or rerun_due:
        return (f"REPLACEMENT_BEFORE_DEV_COMPLETE: DEV is not complete ({len(pending)} run(s) not run, "
                f"{len(rerun_due)} L5 rerun(s) due: {(pending + rerun_due)[:3]}); a replacement runs after DEV "
                "(record 1 of 2026-12-07 §6.1 a)")
    return None


def is_v4_replacement_campaign(campaign_id: object, cfg: Any | None = None) -> bool:
    """True for the replacement campaign (record 1 §6.1 a), by its id or by the id of its resolved config."""
    from paper1.nvidia_contract import V4_REPLACEMENT_CAMPAIGN_ID

    return (str(campaign_id) == V4_REPLACEMENT_CAMPAIGN_ID
            or getattr(cfg, "campaign_id", None) == V4_REPLACEMENT_CAMPAIGN_ID)


def replaceable_dev_runs() -> dict[str, tuple[str, int]]:
    """Lost-run id -> (cell id, seed) of every DEV OPEN-DEV SELECTION run a replacement may take the place of:
    the SELECTION seeds of the DEV cells RHO040/075/092 (signed cell table), NATURAL_EOS, main7b."""
    from paper1.nvidia_contract import (
        V4_REPLACEMENT_CELLS,
        V4_REPLACEMENT_STAGE,
        Split,
        v4_cell_table,
    )

    table = v4_cell_table()
    out: dict[str, tuple[str, int]] = {}
    for cell_id in V4_REPLACEMENT_CELLS:
        cell = table[(V4_REPLACEMENT_STAGE, cell_id)]
        for ss in cell.seed_splits:
            if ss.split is Split.SELECTION:
                run_id = f"{V4_DEV_CAMPAIGN_ID}-main7b-{V4_REPLACEMENT_STAGE}-{cell_id}-NATURAL_EOS-seed{ss.seed}"
                out[run_id] = (cell_id, int(ss.seed))
    return out


# Reviewer ruling 2026-12-09 Q35 (last paragraph): lost runs are taken in the order of DEV's run table (the DEV
# config's ``expand_runs`` order), never in the order the operator types them; with more than three lost runs
# the first three in that order are replaced and the rest are reported as not replaced.
REPLACEMENT_NOT_REPLACED_REASON = "MORE_LOST_RUNS_THAN_REPLACEMENT_SEEDS"


# Reviewer ruling 2026-12-09 Q42/Q43 (Q43.3): the DEV config read for the run-table order is checked against the
# SHA-256 the release descriptor records for it (``file_digests``) before use; the descriptor is the one beside the
# config, under the same root.
DEV_CONFIG_RELPATH = f"configs/{V4_DEV_CAMPAIGN_ID}.toml"
RELEASE_DESCRIPTOR_RELPATH = "environment/nvidia/release.json"
REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH = "REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH"
REPLACEMENT_DEV_CONFIG_UNBOUND = "REPLACEMENT_DEV_CONFIG_UNBOUND"


def _repo_root() -> Path:
    """The release tree that holds the DEV config and its descriptor: nvidia_release's release-root finder
    (``PAPER1_RELEASE_ROOT``, set to ``/opt/paper1`` in the image, else the source checkout; RELEASE_ROOT_NOT_FOUND
    otherwise). Reviewer ruling 2026-12-10 Q44: never ``Path(__file__).parents[2]``, which in the image's installed
    (non-editable) layout is ``<venv>/lib/python3.12``."""
    from paper1.nvidia_release import release_root

    return release_root()


def _recorded_dev_config_sha256(root: Path) -> str:
    """The SHA-256 ``release.json`` ``file_digests`` records for the DEV config; ValueError(UNBOUND) otherwise."""
    path = root / RELEASE_DESCRIPTOR_RELPATH
    try:
        release = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{REPLACEMENT_DEV_CONFIG_UNBOUND}: {path} is not a readable release descriptor ({exc}); "
                         f"{DEV_CONFIG_RELPATH} is not used unchecked") from None
    digests = release.get("file_digests") if isinstance(release, dict) else None
    expected = digests.get(DEV_CONFIG_RELPATH) if isinstance(digests, dict) else None
    if not isinstance(expected, str) or len(expected) != 64:
        raise ValueError(f"{REPLACEMENT_DEV_CONFIG_UNBOUND}: {path} file_digests records no SHA-256 for "
                         f"{DEV_CONFIG_RELPATH}")
    return expected


def _dev_run_table_order(root: Path | None = None) -> dict[str, int]:
    """Run id -> position in the 7B DEV campaign's run table (``expand_runs`` of its config), once the config's
    SHA-256 equals the one the release descriptor records (REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH otherwise)."""
    from paper1.nvidia_contract import expand_runs, load_campaign

    root = _repo_root() if root is None else Path(root)
    expected = _recorded_dev_config_sha256(root)
    path = root / DEV_CONFIG_RELPATH
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        raise ValueError(f"{REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH}: {DEV_CONFIG_RELPATH} has SHA-256 {actual}, "
                         f"{RELEASE_DESCRIPTOR_RELPATH} records {expected}")
    return {str(r.run_id): k for k, r in enumerate(expand_runs(load_campaign(path)))}


def lost_runs_in_dev_table_order(dev_runs: Mapping[str, Any]) -> list[str]:
    """Every replaceable DEV run (OPEN-DEV SELECTION, lost to a client timeout after measurement) in the order
    of DEV's run table (reviewer ruling 2026-12-09 Q35)."""
    order = _dev_run_table_order()
    lost = [rid for rid in replaceable_dev_runs() if _replacement_eligibility_refusal(rid, dev_runs) is None]
    missing = [rid for rid in lost if rid not in order]
    if missing:
        raise ValueError(f"REPLACEMENT_RUN_NOT_IN_DEV_TABLE: {missing} are not runs of the DEV config")
    return sorted(lost, key=order.__getitem__)


def replacement_plan(dev_runs: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """(lost runs to replace, lost runs not replaced): the first three lost runs in DEV run-table order take
    the seeds 127, 131, 137 (record 1 §6.1 a); any further lost run is reported as not replaced (Q35)."""
    from paper1.nvidia_contract import V4_REPLACEMENT_SEEDS

    ordered = lost_runs_in_dev_table_order(dev_runs)
    k = len(V4_REPLACEMENT_SEEDS)
    return ordered[:k], ordered[k:]


def _replacement_eligibility_refusal(lost_run_id: str, dev_runs: Mapping[str, Any]) -> str | None:
    """None when ``lost_run_id`` is a DEV OPEN-DEV SELECTION run lost to a client timeout after measurement."""
    from paper1.nvidia_campaign import RERUN_AUTOMATIC_REASONS

    if lost_run_id not in replaceable_dev_runs():
        if lost_run_id.startswith(V4_FINAL_CAMPAIGN_ID) or "-E3-" in lost_run_id or "-E5-" in lost_run_id \
                or "-E6-" in lost_run_id:
            why = "a FINAL run is never replaced (record 1 of 2026-12-07 §6.1 (c))"
        elif is_v4_replacement_campaign(lost_run_id.split("-main7b-")[0]):
            why = "a lost replacement is accepted with fewer runs and reported, never replaced (§6.1 a)"
        else:
            why = ("only a DEV OPEN-DEV SELECTION run (RHO040/075/092, seeds 47/61/79) is replaced (§6.1 a); "
                   "TRAIN takes the top-up (§6.1 b), FINAL is never replaced (§6.1 (c))")
        return f"REPLACEMENT_RUN_NOT_ELIGIBLE: {lost_run_id}: {why}"
    entry = dev_runs.get(lost_run_id)
    if not isinstance(entry, Mapping):
        return f"REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS: {lost_run_id} is not in the DEV ledger"
    status, reason = entry.get("status"), entry.get("reason")
    if reason in RERUN_AUTOMATIC_REASONS or status in _DEV_RUN_PENDING:
        return (f"REPLACEMENT_LOST_BEFORE_MEASUREMENT: {lost_run_id} is {status} ({reason}); a run lost before "
                "measurement follows run-limits L5 (the rerun rule), not a replacement")
    if status != "PARTIAL" or reason != REPLACEMENT_LOSS_REASON:
        return (f"REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS: {lost_run_id} is {status} ({reason}); record 1 §6.1 (a) "
                f"replaces a run lost to a client timeout (PARTIAL {REPLACEMENT_LOSS_REASON}) only")
    return None
