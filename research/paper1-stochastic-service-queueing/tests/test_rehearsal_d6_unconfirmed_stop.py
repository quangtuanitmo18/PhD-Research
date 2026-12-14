"""R2 run 3, D6 item (d): the forced SELECTION loss ends as an unconfirmed stop and the driver runs the production
procedure (reviewer ruling 2026-12-11 item 50 (d); round 13: L9 correction).

With the right request ids the stalled request ends the run PARTIAL ``BUDGET_CEILING_EXCEEDED`` with an unconfirmed
stop (``CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST``), not the replaceable ``CLIENT_TIMEOUT_CONFIRMED_STOP``
(item 50, confirmed by the reviewer). At that stop the driver does what the operator does (run-limits operator
addendum §6 and §8; unconfirmed-stop note U1-U7): ``paper1ctl stop-owned``, ``paper1ctl resolve-unconfirmed-stop
--operator ...`` (which runs the four L4 checks with no lock held, U2), the L4 checks read back from the record it
wrote, a probe that resolving the same stop again refuses ``ALREADY_RESOLVED``, then the resume collect. DEV then
completes with one PARTIAL run, no replacement is named (the loss is not replaceable, item 50 (b)) and the rest of
the order runs. Every subprocess step is recorded and answered here (no harness venv, no port, no fake engine:
the fixture answers stand in for the pod-side tools).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv
from tests.test_rehearsal_contingent_stages import _dev_ledger, _entry, _Recorder

DEV = drv.DEV
STOP_REASON = "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST"
STOP_ID = "stop-0001"
OTHER = f"{DEV}-tiny-CL-MIX1-K04"


class _Pod(_Recorder):
    """The recorder with the pod-side answers of the D6 path: the faulted collect leaves the lost run PARTIAL
    BUDGET_CEILING_EXCEEDED with an unconfirmed stop and the other run not started; resolve writes record 1 the
    first time and refuses ALREADY_RESOLVED after; the resume collect completes the other run."""

    def __init__(self, tmp: Path, lost: str, *, resolve_ok: bool = True, after_resume: str = "NOTHING_TO_RESOLVE") -> None:
        super().__init__(tmp, lose_open_dev_selection_run=True, loss_request_infix="measurement")
        self.lost, self.resolve_ok, self.resolved = lost, resolve_ok, 0
        self.after_resume = after_resume  # the answer of the post-resume probe ("" = it writes a record)

    def _ledger(self) -> dict[str, Any]:
        return json.loads((self.root / DEV / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))

    def _write(self, ledger: dict[str, Any]) -> None:
        (self.root / DEV / "manifest" / "campaign-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")

    def run(self, step: str, campaign: str | None, argv: list[str], **kw: Any) -> bool:
        self.calls.append((step, [str(a) for a in argv], dict(kw.get("extra_env") or {})))
        if step == f"{DEV}.probe-resolve-after-resume":
            if self.after_resume:
                self.record(step, campaign, argv, 2, 0.0, "REFUSED",
                            f"resolve-unconfirmed-stop refused: {self.after_resume}: the ledger records no unconfirmed stop")
                return False
            self.record(step, campaign, argv, 0, 0.0, "PASS")
            return True
        if step == f"{DEV}.collect":
            _dev_ledger(self.root, {self.lost: _entry("PARTIAL", "BUDGET_CEILING_EXCEEDED"),
                                    OTHER: _entry("PLANNED_NOT_STARTED")})
            ledger = self._ledger()
            ledger.update(unsafe_unconfirmed_stop=True, stop_confirmed=False, unconfirmed_stop_reason=STOP_REASON,
                          unconfirmed_stop_id=STOP_ID)
            self._write(ledger)
            self.record(step, campaign, argv, 2, 0.0, "REFUSED", "collect refused: UnconfirmedStopError")
            return False
        if step.startswith(f"{DEV}.resolve-unconfirmed-stop") or step == f"{DEV}.probe-resolve-again":
            if self.resolved or not self.resolve_ok:
                code = "ALREADY_RESOLVED" if self.resolved else "LAUNCHER_LOCK_PRESENT"
                self.record(step, campaign, argv, 2, 0.0, "REFUSED", f"resolve-unconfirmed-stop refused: {code}")
                return False
            self.resolved += 1
            rec = {"stop_reason": STOP_REASON, "unconfirmed_stop_id": STOP_ID, "run_id": self.lost,
                   "checks": {n: {"passed": True} for n in ("lock_released", "no_process_references_campaign",
                                                            "no_gpu_compute_process", "vllm_port_closed")}}
            path = self.root / DEV / "manifest" / "unconfirmed-stop-resolutions" / "1.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(rec), encoding="utf-8")
            ledger = self._ledger()
            ledger["unconfirmed_stop_resolved"] = {"path": "manifest/unconfirmed-stop-resolutions/1.json"}
            self._write(ledger)
        if step == f"{DEV}.collect-resume":
            ledger = self._ledger()
            ledger["runs"][OTHER] = _entry("COMPLETE")
            self._write(ledger)
        self.record(step, campaign, argv, 0, 0.0, "PASS")
        return True


def _pod(tmp_path: Path, **kw: Any) -> _Pod:
    return _Pod(tmp_path, drv.first_replaceable_dev_run(), **kw)


def test_the_unconfirmed_stop_is_resolved_as_the_operator_does_and_dev_completes(tmp_path: Path) -> None:
    r = _pod(tmp_path)
    r.all()
    steps = r.steps()
    dev = [s for s in steps if s.startswith(f"{DEV}.")]
    i = dev.index(f"{DEV}.collect")
    assert dev[i:i + 5] == [f"{DEV}.collect", f"{DEV}.stop-owned-at-stop", f"{DEV}.resolve-unconfirmed-stop",
                            f"{DEV}.probe-resolve-again", f"{DEV}.collect-resume"]
    _s, argv, _e = r.call(f"{DEV}.resolve-unconfirmed-stop")
    assert argv[:2] == ["paper1ctl", "resolve-unconfirmed-stop"] and argv[argv.index("--campaign") + 1] == DEV
    assert argv[argv.index("--operator") + 1] == drv.REHEARSAL_OPERATOR
    assert r.call(f"{DEV}.probe-resolve-again")[1] == argv  # the same command again
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{DEV}.unconfirmed-stop"]["status"] == "PASS"
    assert rows[f"{DEV}.unconfirmed-stop"]["stop_reason"] == STOP_REASON
    assert rows[f"{DEV}.l4-checks"]["status"] == "PASS" and rows[f"{DEV}.l4-checks"]["unconfirmed_stop_id"] == STOP_ID
    probe = rows[f"{DEV}.probe-already-resolved"]
    assert probe["status"] == "PASS" and probe["refusal"] == "ALREADY_RESOLVED"
    loss = rows[f"{DEV}.loss-check"]
    assert loss["status"] == "PASS" and loss["lost_run_id"] == r.lost
    assert loss["loss_kind"] == "UNCONFIRMED_STOP_NOT_REPLACEABLE"
    # item 50 (b): not replaced -> FEWER_SELECTION_RUNS on the Mac; the replacement campaign is not run
    assert not any(s.startswith(f"{drv.REPLACEMENT}.name-replacement") for s in steps)
    assert f"{drv.DEV_3B}.init" in steps and f"{drv.FINAL}.init" in steps


def test_a_refused_resolution_stops_dev_without_a_resume(tmp_path: Path) -> None:
    r = _pod(tmp_path, resolve_ok=False)
    r.all()
    steps = r.steps()
    assert f"{DEV}.resolve-unconfirmed-stop" in steps and f"{DEV}.collect-resume" not in steps
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{DEV}.resolve-unconfirmed-stop"]["status"] == "REFUSED"
    assert f"{drv.DEV_3B}.init" not in steps  # DEV did not pass


def test_the_confirmed_client_timeout_path_is_unchanged(tmp_path: Path) -> None:
    """Without an unconfirmed stop in the ledger (the CLIENT_TIMEOUT_CONFIRMED_STOP shape) no resolve step runs."""
    from paper1 import nvidia_commands as cmds

    r = _Recorder(tmp_path, lose_open_dev_selection_run=True)
    lost = drv.first_replaceable_dev_run()
    _dev_ledger(r.root, {lost: _entry("PARTIAL", cmds.REPLACEMENT_LOSS_REASON), OTHER: _entry("COMPLETE")})
    r.all()
    assert not any("resolve" in s or "stop-owned-at-stop" in s for s in r.steps())
    rows = {row["step"]: row for row in r.outcome_rows()}
    assert rows[f"{DEV}.loss-check"]["loss_kind"] == "CLIENT_TIMEOUT_CONFIRMED_STOP"


# Reviewer ruling 2026-12-14 item 53: the pre-resume probe stays (ALREADY_RESOLVED); a post-resume probe runs the
# same command and only records what the code answers (no expectation beyond "recorded").


def test_a_post_resume_probe_records_the_answer_and_never_stops_the_order(tmp_path: Path) -> None:
    r = _pod(tmp_path)
    r.all()
    dev = [s for s in r.steps() if s.startswith(f"{DEV}.")]
    i = dev.index(f"{DEV}.collect-resume")
    assert dev[i:i + 2] == [f"{DEV}.collect-resume", f"{DEV}.probe-resolve-after-resume"]
    assert r.call(f"{DEV}.probe-resolve-after-resume")[1] == r.call(f"{DEV}.resolve-unconfirmed-stop")[1]
    rows = {row["step"]: row for row in r.outcome_rows()}
    rec = rows[f"{DEV}.probe-after-resume-recorded"]
    assert rec["status"] == "PASS" and rec["rc"] == 0
    assert rec["probe_rc"] == 2 and rec["answer"] == "NOTHING_TO_RESOLVE"
    assert rows[f"{DEV}.probe-already-resolved"]["refusal"] == "ALREADY_RESOLVED"  # the pre-resume probe stays
    assert rows[f"{DEV}.loss-check"]["status"] == "PASS" and f"{drv.DEV_3B}.init" in r.steps()


def test_the_post_resume_probe_records_a_written_record_too(tmp_path: Path) -> None:
    r = _pod(tmp_path, after_resume="")
    r.all()
    rows = {row["step"]: row for row in r.outcome_rows()}
    rec = rows[f"{DEV}.probe-after-resume-recorded"]
    assert rec["status"] == "PASS" and rec["probe_rc"] == 0 and rec["answer"] == drv.PROBE_WROTE_A_RECORD
    assert f"{drv.DEV_3B}.init" in r.steps()
