"""Budget scope (signed note docs/decisions/2026-11-23-paper1-v4-budget-scope-note.md, B1-B4).

Before the note one budget-usage.json counted the whole campaign and every cap was compared with that
cumulative: estimate's cap counted qualify's time, collect's cap counted all calibration, and a
rehearsal copied the pilot's cumulative (T9 rerun: refused at 3369 s against 2700 s).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from paper1.nvidia_runtime import BudgetExceededError, BudgetWatchdog
from tests.test_nvidia_runtime import FakeMonotonicClock

CID = "p1-nv-budget-scope"
QUAL, EST, MAIN = "a" * 64, "b" * 64, "c" * 64


def _wd(camp: Path, clock: FakeMonotonicClock, sha: str, max_s: float, max_usd: float = 1000.0) -> BudgetWatchdog:
    return BudgetWatchdog(campaign_id=CID, campaign_dir=camp, authorization_sha256=sha, max_seconds=max_s,
                          max_usd=max_usd, hourly_rate_usd=1.0, clock=clock)


def _usage(camp: Path) -> dict:
    return json.loads((camp / "manifest" / "budget-usage.json").read_text())


def test_estimate_cap_does_not_count_qualify_time(tmp_path: Path) -> None:
    clock = FakeMonotonicClock()
    q = _wd(tmp_path, clock, QUAL, 7200)
    clock.advance(7000)
    q.check_and_advance("stage_boundary")
    e = _wd(tmp_path, clock, EST, 14400)
    assert e.authorization_elapsed_seconds == 0.0 and e.cumulative_elapsed_seconds == pytest.approx(7000)
    clock.advance(8000)  # campaign cumulative 15 000 s > 14 400, estimate's own 8000 s < 14 400
    e.check_and_advance("stage_boundary")
    u = _usage(tmp_path)
    assert u["cumulative_elapsed_seconds"] == pytest.approx(15000)  # the record still has everything
    assert u["authorization_elapsed_seconds"] == pytest.approx(8000)
    assert u["by_authorization"][QUAL]["elapsed_seconds"] == pytest.approx(7000)
    assert u["by_authorization"][EST]["elapsed_seconds"] == pytest.approx(8000)
    assert u["remaining_seconds"] == pytest.approx(6400)
    clock.advance(6400)
    with pytest.raises(BudgetExceededError, match="under this authorization"):
        e.check_and_advance("stage_boundary")


def test_collect_cap_is_not_pre_consumed_by_calibration(tmp_path: Path) -> None:
    clock = FakeMonotonicClock()
    for sha, spent in ((QUAL, 5400), (EST, 9000)):
        w = _wd(tmp_path, clock, sha, 20000)
        clock.advance(spent)
        w.check_and_advance("stage_boundary")
    m = _wd(tmp_path, clock, MAIN, 86400, max_usd=55.0)
    assert m.remaining_seconds() == pytest.approx(min(86400, 55.0 * 3600))
    assert m.cumulative_elapsed_seconds == pytest.approx(14400)


def test_resume_under_the_same_authorization_stays_cumulative(tmp_path: Path) -> None:
    """B3: a cap-stop followed by a resume under the same authorization makes no progress."""
    clock = FakeMonotonicClock()
    m1 = _wd(tmp_path, clock, MAIN, 100)
    clock.advance(60)
    m1.check_and_advance("stage_boundary")
    m2 = _wd(tmp_path, clock, MAIN, 100)  # a new process, same authorization
    assert m2.authorization_elapsed_seconds == pytest.approx(60)
    clock.advance(40)
    with pytest.raises(BudgetExceededError):
        m2.check_and_advance("stage_boundary")
    m3 = _wd(tmp_path, clock, MAIN, 100)
    with pytest.raises(BudgetExceededError):
        m3.check_and_advance("stage_boundary")


def test_uncheckpointed_time_at_restart_belongs_to_the_running_authorization(tmp_path: Path) -> None:
    clock = FakeMonotonicClock()
    q = _wd(tmp_path, clock, QUAL, 7200)
    clock.advance(100)
    q.check_and_advance("stage_boundary")
    clock.advance(50)  # never checkpointed
    e = _wd(tmp_path, clock, EST, 14400)
    assert e.authorization_elapsed_seconds == 0.0
    assert e.snapshot()["by_authorization"][QUAL]["elapsed_seconds"] == pytest.approx(150)


def test_a_pre_note_file_keeps_its_meaning(tmp_path: Path) -> None:
    """B1: a budget-usage.json without by_authorization belongs wholly to the authorization it names."""
    clock = FakeMonotonicClock()
    w = _wd(tmp_path, clock, MAIN, 1000)
    clock.advance(300)
    w.check_and_advance("stage_boundary")
    path = tmp_path / "manifest" / "budget-usage.json"
    old = _usage(tmp_path)
    for k in ("by_authorization", "authorization_elapsed_seconds", "authorization_estimated_usd", "budget_scope"):
        old.pop(k)
    path.write_text(json.dumps(old))
    assert _wd(tmp_path, clock, MAIN, 1000).authorization_elapsed_seconds == pytest.approx(300)
    assert _wd(tmp_path, clock, EST, 1000).authorization_elapsed_seconds == 0.0


def test_a_rehearsal_starts_with_a_fresh_budget(tmp_path: Path) -> None:
    """B2: the pilot's budget files are kept as read-only provenance and the rehearsal counts from 0;
    the pilot directory is unchanged."""
    from paper1 import nvidia_rehearsal as rh
    from tests.test_nvidia_rehearsal_collect_e2e import _tree_hashes
    from tests.v4_pilot_collect_fixtures import seat_and_freeze

    _seeded, pilot_dir, _toml, _runs, _hooks, _trace = seat_and_freeze(tmp_path / "pilot")
    clock = FakeMonotonicClock()
    cal = BudgetWatchdog(campaign_id=pilot_dir.name, campaign_dir=pilot_dir, authorization_sha256=EST,
                         max_seconds=14400, max_usd=10.0, hourly_rate_usd=2.19, clock=clock)
    clock.advance(3369.26)  # the T9 calibration time
    cal.check_and_advance("stage_boundary")
    before = _tree_hashes(pilot_dir)
    reh = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=tmp_path / "rehearsal")
    assert _tree_hashes(pilot_dir) == before
    assert not (reh / "manifest" / "budget-usage.json").exists()
    prov = reh / "manifest" / rh.PILOT_PROVENANCE_DIR / "budget-usage.json"
    assert json.loads(prov.read_text())["cumulative_elapsed_seconds"] == pytest.approx(3369.26)
    assert not os.access(prov, os.W_OK) or os.geteuid() == 0
    assert hashlib.sha256(prov.read_bytes()).hexdigest() == before["manifest/budget-usage.json"]
    ledger_path = reh / "manifest" / "campaign-ledger.json"  # a frozen pilot may not have one yet
    if ledger_path.exists():
        assert "budget_usage" not in json.loads(ledger_path.read_text())
    w = BudgetWatchdog(campaign_id=reh.name, campaign_dir=reh, authorization_sha256=MAIN,
                       max_seconds=2700, max_usd=2.0, hourly_rate_usd=2.19, clock=clock)
    assert w.cumulative_elapsed_seconds == 0.0 and w.remaining_seconds() > 0.0


def test_the_rehearsal_drops_the_pilot_ledger_budget_block(tmp_path: Path) -> None:
    from paper1.nvidia_rehearsal import PILOT_PROVENANCE_DIR, _start_rehearsal_budget_fresh

    manifest = tmp_path / "manifest"
    manifest.mkdir()
    (manifest / "campaign-ledger.json").write_text(json.dumps(
        {"state": "FROZEN", "runs": {}, "budget_usage": {"cumulative_elapsed_seconds": 3369.26}}))
    (manifest / "budget-usage.json").write_text(json.dumps({"cumulative_elapsed_seconds": 3369.26}))
    _start_rehearsal_budget_fresh(manifest)
    assert "budget_usage" not in json.loads((manifest / "campaign-ledger.json").read_text())
    assert not (manifest / "budget-usage.json").exists()
    prov = json.loads((manifest / PILOT_PROVENANCE_DIR / "campaign-ledger.json").read_text())
    assert prov["budget_usage"]["cumulative_elapsed_seconds"] == 3369.26
