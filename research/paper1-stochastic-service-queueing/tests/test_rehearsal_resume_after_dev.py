"""``run <scratch> <out> --resume-after-dev``: the three-campaign rehearsal continued after a finished DEV
(batch plan (iii) R2 run 2).

R2 run 2's first attempt (2026-12-10) ran DEV to the end on the current release (44/44 COMPLETE, stop-owned and
verify PASS) and then stopped at the driver's own loss check, because the forced loss stalled nothing. The second
attempt showed that a mid-stream stall past the client timeout ends as an unconfirmed stop, not as the replaceable
loss (reported, production code not changed). The default path does not need a lost run, so the order continues
from the finished DEV: the DEV tree is checked first (same release descriptor as the code root, every planned run
COMPLETE, DEV complete in the replacement tool's sense), then DEV-3B, the exports, the contingent stages asked for and
FINAL, in the order of ``all`` and with no other step skipped.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_contingent_stages import DEFAULT_ORDER, _dev_ledger, _entry, _Recorder

DEV, DEV_3B, FINAL = drv.DEV, drv.DEV_3B, drv.FINAL


def _finished_dev(r: _Recorder) -> None:
    from paper1.nvidia_contract import expand_runs, load_campaign

    cfg = load_campaign(r.chain.PROJECT / "configs" / f"{DEV}.toml")
    _dev_ledger(r.root, {str(run.run_id): _entry("COMPLETE") for run in expand_runs(cfg)})
    (r.root / DEV / "manifest" / "release.json").write_bytes(r.chain.RELEASE.read_bytes())


def test_resume_after_dev_runs_the_rest_of_the_default_order(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    _finished_dev(r)
    r.resume_after_dev()
    dev_steps = [s for s in DEFAULT_ORDER if s.startswith(f"{DEV}.") and s != f"{DEV}.export"]
    assert r.steps() == [s for s in DEFAULT_ORDER if s not in dev_steps]
    rows = [json.loads(x) for x in r.outcomes.read_text(encoding="utf-8").splitlines()]
    (check,) = [row for row in rows if row["step"] == f"{DEV}.reuse-check"]
    assert check["status"] == "PASS" and check["complete_runs"] == 44


def test_resume_after_dev_with_a_top_up_runs_it_before_final(tmp_path: Path) -> None:
    r = _Recorder(tmp_path, topup_cells=(("OPEN-DEV", "RHO092"),))
    _finished_dev(r)
    r.resume_after_dev()
    steps = r.steps()
    assert any(s.startswith(f"{drv.TOPUP}.") for s in steps)
    assert max(i for i, s in enumerate(steps) if s.startswith(f"{drv.TOPUP}.")) < steps.index(f"{FINAL}.init")


def test_resume_refuses_a_dev_with_a_run_not_complete(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    _finished_dev(r)
    path = r.root / DEV / "manifest" / "campaign-ledger.json"
    runs = json.loads(path.read_text(encoding="utf-8"))["runs"]
    first = min(runs)
    runs[first] = _entry("PARTIAL", "BUDGET_CEILING_EXCEEDED")
    path.write_text(json.dumps({"runs": runs}), encoding="utf-8")
    r.resume_after_dev()
    rows = [json.loads(x) for x in r.outcomes.read_text(encoding="utf-8").splitlines()]
    (check,) = [row for row in rows if row["step"] == f"{DEV}.reuse-check"]
    assert check["status"] == "REFUSED" and "DEV_REUSE_NOT_COMPLETE" in check["reason"]
    assert not any(s.startswith((f"{DEV_3B}.", f"{FINAL}.")) for s in r.steps())


def test_resume_refuses_a_dev_made_with_another_release(tmp_path: Path) -> None:
    r = _Recorder(tmp_path)
    _finished_dev(r)
    (r.root / DEV / "manifest" / "release.json").write_text("{}", encoding="utf-8")
    r.resume_after_dev()
    rows = [json.loads(x) for x in r.outcomes.read_text(encoding="utf-8").splitlines()]
    (check,) = [row for row in rows if row["step"] == f"{DEV}.reuse-check"]
    assert check["status"] == "REFUSED" and "DEV_REUSE_RELEASE_DIFFERS" in check["reason"]
    assert not any(s.startswith(f"{DEV_3B}.") for s in r.steps())
