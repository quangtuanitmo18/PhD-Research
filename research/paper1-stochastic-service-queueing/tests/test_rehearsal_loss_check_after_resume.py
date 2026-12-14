"""R2 run 3 attempt 1 (2026-12-14): the driver's DEV loss check after the resume.

On the fake engine the resume collect does what ruling 2026-12-14 item 53 read from the code: the watchdog's
``accept_unconfirmed_stop_resolution`` clears the stop flags and every later ledger write carries
``unsafe_unconfirmed_stop`` False, ``stop_confirmed`` True and ``unconfirmed_stop_id`` None (the post-resume probe
answered NOTHING_TO_RESOLVE). The loss check still required the stop to be open, so it refused LOSS_NOT_AS_FORCED
although the lost run was PARTIAL BUDGET_CEILING_EXCEEDED with a resolution record for it. The D6 fixture kept the
flags set after the resume, unlike the real code; here the resume clears them. The check now binds the loss to the
resolution record the ledger names: its ``run_id`` is the lost run and its four L4 checks passed (before or after
the resume). Test harness only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_d6_unconfirmed_stop import _Pod

DEV = drv.DEV


class _RealResume(_Pod):
    """The D6 fixture with the resume as the code does it: the stop flags are cleared, the record stays named."""

    def __init__(self, tmp: Path, *, record_run: str | None = None, failed_check: bool = False) -> None:
        super().__init__(tmp, drv.first_replaceable_dev_run())
        self.record_run, self.failed_check = record_run, failed_check

    def run(self, step: str, campaign: str | None, argv: list[str], **kw: Any) -> bool:
        ok = super().run(step, campaign, argv, **kw)
        path = self.root / DEV / "manifest" / "unconfirmed-stop-resolutions" / "1.json"
        if step == f"{DEV}.resolve-unconfirmed-stop" and path.is_file():
            rec = json.loads(path.read_text(encoding="utf-8"))
            if self.record_run is not None:
                rec["run_id"] = self.record_run
            if self.failed_check:
                rec["checks"]["vllm_port_closed"] = {"passed": False}
            path.write_text(json.dumps(rec), encoding="utf-8")
        if step == f"{DEV}.collect-resume":
            ledger = self._ledger()
            ledger.update(unsafe_unconfirmed_stop=False, stop_confirmed=True, unconfirmed_stop_id=None)
            self._write(ledger)
        return ok


def _rows(r: _Pod) -> dict[str, dict[str, Any]]:
    return {row["step"]: row for row in r.outcome_rows()}


def test_the_loss_check_passes_after_a_resume_that_cleared_the_stop(tmp_path: Path) -> None:
    r = _RealResume(tmp_path)
    r.all()
    rows = _rows(r)
    assert rows[f"{DEV}.loss-check"]["status"] == "PASS", rows[f"{DEV}.loss-check"]["reason"]
    assert rows[f"{DEV}.loss-check"]["loss_kind"] == "UNCONFIRMED_STOP_NOT_REPLACEABLE"
    assert f"{drv.DEV_3B}.init" in r.steps()


def test_the_loss_check_refuses_a_record_of_another_run(tmp_path: Path) -> None:
    r = _RealResume(tmp_path, record_run=f"{DEV}-some-other-run")
    r.all()
    row = _rows(r)[f"{DEV}.loss-check"]
    assert row["status"] == "REFUSED" and "LOSS_NOT_AS_FORCED" in row["reason"]


def test_the_loss_check_refuses_a_record_with_a_failed_l4_check(tmp_path: Path) -> None:
    r = _RealResume(tmp_path, failed_check=True)
    r.all()
    rows = _rows(r)
    # the driver already stops at its own L4 read-back; the loss check is never reached with a failed record
    assert rows[f"{DEV}.l4-checks"]["status"] == "REFUSED"
    assert f"{DEV}.loss-check" not in rows
