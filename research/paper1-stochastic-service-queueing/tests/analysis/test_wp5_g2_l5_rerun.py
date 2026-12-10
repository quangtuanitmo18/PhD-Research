"""G2: a TRAIN run is lost only when no run-limits L5 rerun is still due (reviewer ruling 2026-12-10 Q45 (d)).

The ruling conditions the G2 addendum choice "a TRAIN run is lost when PARTIAL or FAILED" on I3's "DEV complete"
definition: a FAILED run whose reason is rerun automatically (``RERUN_AUTOMATIC_REASONS``) with fewer than
``MAX_ATTEMPTS`` attempts still has its L5 rerun due, so it is neither flagged nor replaced by a top-up; once no rerun
is due it is lost. The definition is reused by symbol (``paper1.nvidia_replacement.l5_rerun_still_due``, the predicate
of ``v4_dev_complete_refusal``, moved out of ``nvidia_commands`` like the rest of the replacement rule, Q42/Q43). Two
lost TRAIN runs in one cell with one top-up: the top-up fills seed 11 first, the other is flagged under G2 addendum §2.

Synthetic trees of ``test_wp5_g2_addendum`` (real run ids, real-format traces). No FINAL data.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.analysis.test_wp5_g2_addendum import (  # noqa: F401  (autouse fixture)
    CT,
    FLAG_KEY,
    _dev_config_bound,
    _inputs,
    _set_status,
    _world,
    dev_id,
    topup_id,
)


def _set_attempts(campaign: Path, run_id: str, status: str, reason: str, n_attempts: int | None) -> None:
    """The run's ledger entry as run-limits L5 leaves it: status/reason of the last attempt; ``attempts`` absent
    (a run with one attempt, as before L5) or ``n_attempts`` objects."""
    path = campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(path.read_text())
    entry = ledger["runs"][run_id]
    entry["status"], entry["reason"] = status, reason
    entry.pop("attempts", None)
    if n_attempts is not None:
        entry["attempts"] = [{"attempt": k + 1, "status": status, "reason": reason, "failure_artifact": None,
                              "boot_id_start": None} for k in range(n_attempts)]
    path.write_text(json.dumps(ledger))


def test_the_rule_is_i3s_dev_complete_predicate_by_symbol():
    from paper1 import nvidia_commands as cmds
    from paper1 import nvidia_replacement as rep
    from paper1.nvidia_campaign import MAX_ATTEMPTS, RERUN_AUTOMATIC_REASONS

    assert cmds.v4_dev_complete_refusal is rep.v4_dev_complete_refusal  # re-imported, pod side unchanged
    reason = min(RERUN_AUTOMATIC_REASONS)
    assert rep.l5_rerun_still_due({"status": "FAILED", "reason": reason})  # one attempt (no attempts list)
    assert not rep.l5_rerun_still_due({"status": "FAILED", "reason": reason, "attempts": [{}] * MAX_ATTEMPTS})
    assert not rep.l5_rerun_still_due({"status": "FAILED", "reason": "ENGINE_EXITED"})
    # by I3's definition only a FAILED run has an L5 rerun due; a PARTIAL run (it measured) never has one
    assert not rep.l5_rerun_still_due({"status": "PARTIAL", "reason": reason})
    # v4_dev_complete_refusal uses the same predicate
    assert rep.v4_dev_complete_refusal({"r": {"status": "FAILED", "reason": reason}}) is not None
    assert rep.v4_dev_complete_refusal({"r": {"status": "FAILED", "reason": reason,
                                              "attempts": [{}] * MAX_ATTEMPTS}}) is None


def test_a_train_run_with_an_l5_rerun_due_is_not_lost_then_lost_once_no_rerun_is_due(tmp_path):
    from paper1.nvidia_campaign import MAX_ATTEMPTS, RERUN_AUTOMATIC_REASONS

    reason = min(RERUN_AUTOMATIC_REASONS)
    campaign, assets, _rep, top, _lost = _world(tmp_path, topup_cells=("RHO040",))
    rid = dev_id("RHO040", 11)
    # attempt 1 failed before measurement, its L5 rerun still due: DEV is not complete, the run is not lost
    _set_attempts(campaign, rid, "FAILED", reason, None)
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert FLAG_KEY not in g2  # not flagged
    assert g2["runs"][topup_id("RHO040")]["stands_in_for"] is None  # not replaced: the top-up is an extra run
    assert g2["extra_runs"] == [topup_id("RHO040")] and g2["stand_ins"] == []
    assert g2["outcome"] == "NOT_EVALUATED" and g2["missing_cells_or_seeds"] == ["RHO040|11"]
    # the rerun ran and failed too (MAX_ATTEMPTS attempts): no rerun is due, the run is lost and the top-up stands in
    _set_attempts(campaign, rid, "FAILED", reason, MAX_ATTEMPTS)
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert g2["runs"][topup_id("RHO040")]["stands_in_for"] == rid
    assert g2["outcome"] == "PASS" and g2["missing_cells_or_seeds"] == [] and FLAG_KEY not in g2


def test_a_lost_train_run_with_its_rerun_due_is_not_flagged_without_a_top_up(tmp_path):
    from paper1.nvidia_campaign import MAX_ATTEMPTS, RERUN_AUTOMATIC_REASONS

    reason = min(RERUN_AUTOMATIC_REASONS)
    campaign, assets, _rep, top, _lost = _world(tmp_path, topup_cells=("RHO092",))
    rid = dev_id("RHO040", 29)
    _set_attempts(campaign, rid, "FAILED", reason, 1)
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert FLAG_KEY not in g2 and g2["outcome"] == "NOT_EVALUATED"
    _set_attempts(campaign, rid, "FAILED", reason, MAX_ATTEMPTS)
    g2 = _inputs(campaign, assets, top=top)["g2"]
    (entry,) = g2[FLAG_KEY]["lost_runs"]
    assert entry["lost_run_id"] == rid and entry["reason"] == "NO_COMPLETE_TOPUP_RUN" and entry["dev_status"] == "FAILED"
    assert g2["outcome"] == "PASS" and g2["missing_cells_or_seeds"] == ["RHO040|29"]


def test_two_lost_train_runs_in_a_cell_the_top_up_fills_seed_11_the_other_follows_section_2(tmp_path):
    campaign, assets, _rep, top, lost = _world(tmp_path, lost_train=(("RHO040", 29), ("RHO040", 11)),
                                               topup_cells=("RHO040",))
    assert sorted(lost) == sorted([dev_id("RHO040", 11), dev_id("RHO040", 29)])
    g2 = _inputs(campaign, assets, top=top)["g2"]
    assert g2["runs"][topup_id("RHO040")]["stands_in_for"] == dev_id("RHO040", 11)
    assert g2["runs"][topup_id("RHO040")]["slot_seed"] == 11
    (entry,) = g2[FLAG_KEY]["lost_runs"]  # §2: still lost, flagged with its split and reason
    assert entry["lost_run_id"] == dev_id("RHO040", 29) and entry["split"] == "TRAIN" and entry["seed"] == 29
    assert entry["reason"] == "NO_COMPLETE_TOPUP_RUN" and entry["topup_campaign_read"] is True
    assert g2["outcome"] == "PASS" and g2["missing_cells_or_seeds"] == ["RHO040|29"]
    assert _set_status and CT  # the fixture helpers this file shares with the addendum tests
