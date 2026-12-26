"""Run-limits record L5 (signed 2026-11-25): one end-of-campaign rerun for warm-up timeouts.

A run that failed BEFORE measurement started with a reason in ``RERUN_AUTOMATIC_REASONS``
(``WARMUP_TIMEOUT``) is rerun once, after every planned run, with the same seed and request sequence.
Both attempts are kept: the ledger entry gets ``attempts`` (attempt 1's failure artifact moves to
``raw/<run_id>/attempt-1/``), the run's top-level status and reason are those of its last attempt, and
the ledger records ``rerun_order``. Signed retention rule (DR-4 section 8): a fault before the
measurement window is rerun with the same seed; no measured value exists that could select the rerun.

The campaign is the pilot v4 fixture collected through the real CLI with the production
``NvidiaRuntime`` (``tests/test_continue_after_local_failure.py`` helpers); faults are placed by
execution position, which continues across the rerun pass (a rerun has a position of its own).
"""

from __future__ import annotations

import json
import shutil
import signal
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paper1 import nvidia_campaign as camp
from paper1 import nvidia_commands as cmds
from paper1.nvidia_runtime import NvidiaRuntime, SignalTerminated, read_boot_id
from tests.test_continue_after_local_failure import (
    SAME_MODEL,
    WITH_SWITCH,
    _Campaign,
    _failing_warmup,
    _hang_warmup_at,
    _HangingEngine,
    _request_failed,
    _timeout,
)
from tests.v4_pilot_collect_fixtures import PILOT

DONE_OK = ("COMPLETE", "OK")


def _attempt(n: int, status: str, reason: str | None, artifact: str | None) -> dict[str, Any]:
    return {"attempt": n, "status": status, "reason": reason, "failure_artifact": artifact,
            "boot_id_start": read_boot_id()}


def _final(c: _Campaign) -> list[tuple[str, str | None]]:
    """(status, reason) of every run in its FIRST execution position (reruns are not listed twice)."""
    runs = c.ledger()["runs"]
    first = list(dict.fromkeys(c.order))
    return [(runs[rid]["status"], runs[rid]["reason"]) for rid in first + [r for r in c.ids if r not in first]]


def _export_and_verify(c: _Campaign, tmp_path: Path, capsys) -> tuple[dict[str, Any], set[str]]:
    dest = tmp_path / "export"
    rc = cmds.campaign_main(["export", "--campaign", PILOT, "--root", str(c.seeded.root), "--destination", str(dest)],
                            runtime_hooks={"test_allow_target_overrides": True})
    assert rc == 0, capsys.readouterr()
    archive, sums = dest / f"{PILOT}.tar", dest / f"{PILOT}.SHA256SUMS"
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    shutil.copy2(archive, copy_dir / archive.name)
    shutil.copy2(sums, copy_dir / sums.name)
    capsys.readouterr()
    rc = cmds.campaign_main(["verify-copy", "--archive", str(copy_dir / archive.name), "--sums",
                             str(copy_dir / sums.name), "--receipt-out", str(tmp_path / "receipt.json")])
    assert rc == 0, capsys.readouterr()
    with tarfile.open(archive, "r:") as tf:
        names = set(tf.getnames())
    return json.loads((tmp_path / "receipt.json").read_text(encoding="utf-8")), names


# --- the six tests of the brief ------------------------------------------------------------------------


def test_timeout_run_is_rerun_once_at_the_end_and_completes(tmp_path: Path, monkeypatch, capsys) -> None:
    """The real warm-up of the second run times out on a hanging engine; the run is rerun once after
    the last planned run, completes, and both attempts are in the ledger."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch, engine_cls=_HangingEngine)
    _hang_warmup_at(monkeypatch, c, 1, timeout_s=0.5)
    rc = c.collect(real_warmup=True)
    assert rc == 0, capsys.readouterr().err
    a = c.order[1]
    # by the signed run-limits record L5 (2026-11-25): the timed-out run is rerun after the last planned run
    assert len(c.order) == 6 and c.order[5] == a and c.order.count(a) == 2
    assert _final(c) == [DONE_OK] * 5
    ledger = c.ledger()
    assert ledger["state"] == "CAPTURE_COMPLETE"
    assert ledger["rerun_order"] == [a]
    moved = f"raw/{a}/attempt-1/failure-artifact.json"
    assert ledger["runs"][a]["attempts"] == [
        _attempt(1, "FAILED", "WARMUP_TIMEOUT", moved),
        _attempt(2, "COMPLETE", "OK", None),
    ]
    assert "attempts" not in ledger["runs"][c.order[0]]  # a run that was not rerun keeps the old shape
    artifact = json.loads((c.pilot / moved).read_text(encoding="utf-8"))
    assert artifact["reason"] == "WARMUP_TIMEOUT"
    assert artifact["post_failure_checks"]["all_passed"] is True  # attempt 1 went through L4 recovery
    assert not (c.pilot / "raw" / a / "failure-artifact.json").exists()
    assert (c.pilot / "raw" / a / "bundle.json").is_file()


def test_rerun_that_fails_again_stays_failed_with_two_attempts(tmp_path: Path, monkeypatch, capsys) -> None:
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    rc = c.collect(warmup=_failing_warmup(c, {1, 5}, _timeout))
    assert rc == 2, capsys.readouterr().err
    a = c.order[1]
    # by the signed run-limits record L5 (2026-11-25): one rerun only, never a third attempt
    assert len(c.order) == 6 and c.order.count(a) == 2
    assert _final(c) == [DONE_OK, ("FAILED", "WARMUP_TIMEOUT"), DONE_OK, DONE_OK, DONE_OK]
    ledger = c.ledger()
    assert ledger["state"] == "FAILED" and ledger.get("stop_reason") is None
    assert ledger["rerun_order"] == [a]
    assert ledger["runs"][a]["attempts"] == [
        _attempt(1, "FAILED", "WARMUP_TIMEOUT", f"raw/{a}/attempt-1/failure-artifact.json"),
        _attempt(2, "FAILED", "WARMUP_TIMEOUT", f"raw/{a}/failure-artifact.json"),
    ]
    first = json.loads((c.pilot / "raw" / a / "attempt-1" / "failure-artifact.json").read_text(encoding="utf-8"))
    second = json.loads((c.pilot / "raw" / a / "failure-artifact.json").read_text(encoding="utf-8"))
    assert first["post_failure_checks"]["all_passed"] is True
    assert second["post_failure_checks"]["all_passed"] is True  # the failed rerun is another local failure


def test_request_failed_is_not_rerun(tmp_path: Path, monkeypatch, capsys) -> None:
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    rc = c.collect(warmup=_failing_warmup(c, {1}, _request_failed))
    assert rc == 2, capsys.readouterr().err
    assert len(c.order) == 5
    assert _final(c) == [DONE_OK, ("FAILED", "WARMUP_REQUEST_FAILED"), DONE_OK, DONE_OK, DONE_OK]
    ledger = c.ledger()
    assert ledger["state"] == "FAILED"
    assert "rerun_order" not in ledger
    assert all("attempts" not in e for e in ledger["runs"].values())


def test_measurement_phase_failure_is_never_rerun(tmp_path: Path, monkeypatch, capsys) -> None:
    """A run whose bundle does not verify (after measurement) stops the campaign: no rerun pass runs.
    On resume the warm-up timeout of an earlier run is rerun; the measurement failure never is."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    original = camp._raw_evidence.verify_run_evidence

    def verify(bundle_dir: Path):
        if c.position == 4:
            return SimpleNamespace(ok=False, errors=["TEST_INJECTED"])
        return original(bundle_dir)

    monkeypatch.setattr(camp._raw_evidence, "verify_run_evidence", verify)
    warmup = _failing_warmup(c, {1}, _timeout)
    assert c.collect(warmup=warmup) == 2, capsys.readouterr().err
    a, measured = c.order[1], c.order[4]
    assert len(c.order) == 5  # the stop came before the rerun pass
    ledger = c.ledger()
    # by the signed run-limits record L5 (2026-11-25): a pending rerun keeps the campaign resumable
    assert ledger["state"] == "PARTIAL" and "rerun_order" not in ledger
    assert ledger["runs"][measured]["reason"] == "RAW_EVIDENCE_INVALID:TEST_INJECTED"

    assert c.collect(warmup=warmup) == 2, capsys.readouterr().err
    assert c.order[5:] == [a]  # only the warm-up timeout is rerun
    ledger = c.ledger()
    assert ledger["rerun_order"] == [a]
    assert ledger["runs"][a]["status"] == "COMPLETE"
    assert (ledger["runs"][measured]["status"], ledger["runs"][measured]["reason"]) == (
        "FAILED", "RAW_EVIDENCE_INVALID:TEST_INJECTED")
    assert "attempts" not in ledger["runs"][measured]
    assert ledger["state"] == "FAILED"


def test_export_and_verify_copy_accept_attempts(tmp_path: Path, monkeypatch, capsys) -> None:
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    assert c.collect(warmup=_failing_warmup(c, {1}, _timeout)) == 0, capsys.readouterr().err
    a = c.order[1]
    receipt, names = _export_and_verify(c, tmp_path, capsys)
    # by the signed run-limits record L5 (2026-11-25): counted by final status, plus the reruns
    assert (receipt["completed_runs"], receipt["failed_runs"], receipt["partial_runs"], receipt["missing_runs"]) == (
        5, 0, 0, 0)
    assert receipt["rerun_runs"] == 1
    assert receipt["source_campaign_state"] == "CAPTURE_COMPLETE"
    assert f"raw/{a}/attempt-1/failure-artifact.json" in names

    # The transfer check refuses an attempts list that disagrees with the run's status or names an
    # artifact that is not in the archive.
    ledger = c.ledger()
    digests = {n: "0" * 64 for n in names}
    for rid, e in ledger["runs"].items():
        digests[f"raw/{rid}/bundle.json"] = e["bundle_sha256"]
    assert camp._validate_ledger_and_runs_for_transfer(ledger, digests)[-1] == 1
    bad = json.loads(json.dumps(ledger))
    bad["runs"][a]["attempts"][-1]["status"] = "FAILED"
    with pytest.raises(ValueError, match="attempts"):
        camp._validate_ledger_and_runs_for_transfer(bad, digests)
    missing = {k: v for k, v in digests.items() if "attempt-1" not in k}
    with pytest.raises(ValueError, match="attempt"):
        camp._validate_ledger_and_runs_for_transfer(ledger, missing)


def test_ledger_without_attempts_still_transfers(tmp_path: Path, monkeypatch, capsys) -> None:
    """An old-shape ledger (no ``attempts``, no ``rerun_order``) exports and passes verify-copy."""
    c = _Campaign(tmp_path, SAME_MODEL, monkeypatch)
    assert c.collect(warmup=_failing_warmup(c, {1}, _request_failed)) == 2, capsys.readouterr().err
    ledger = c.ledger()
    assert all("attempts" not in e for e in ledger["runs"].values()) and "rerun_order" not in ledger
    receipt, _names = _export_and_verify(c, tmp_path, capsys)
    assert (receipt["completed_runs"], receipt["failed_runs"], receipt["partial_runs"], receipt["missing_runs"]) == (
        4, 1, 0, 0)
    assert receipt["rerun_runs"] == 0
    assert receipt["schema_version"] == "paper1-nvidia-copy-receipt-v2"


# --- the two tests of the task -------------------------------------------------------------------------


def test_rerun_pass_runs_once_across_a_resume(tmp_path: Path, monkeypatch, capsys) -> None:
    """Two warm-up timeouts (7B at position 1, 3B at position 3). SIGTERM arrives while the server for
    the first rerun starts, after the rerun was recorded. The resume runs that rerun and then the rest
    of the rerun pass; no run gets a third attempt."""
    c = _Campaign(tmp_path, WITH_SWITCH, monkeypatch)
    warmup = _failing_warmup(c, {1, 3}, _timeout)
    original_restart = NvidiaRuntime.restart_server
    fired: list[str] = []

    def restart(self, model_id, seed):
        if len(c.order) == 5 and not fired:  # the main loop is done; the rerun pass starts a server
            fired.append(model_id)
            raise SignalTerminated(signal.SIGTERM)
        return original_restart(self, model_id, seed)

    monkeypatch.setattr(NvidiaRuntime, "restart_server", restart)
    c.collect(warmup=warmup)
    capsys.readouterr()
    a, b = c.order[1], c.order[3]
    assert fired == ["main7b"] and len(c.order) == 5
    ledger = c.ledger()
    assert (ledger["state"], ledger["stop_reason"]) == ("PARTIAL", "SIGNAL_TERMINATED")
    assert ledger["rerun_order"] == [a]
    assert ledger["runs"][a]["status"] == "PLANNED_NOT_STARTED"
    assert [x["status"] for x in ledger["runs"][a]["attempts"]] == ["FAILED", "PLANNED_NOT_STARTED"]
    assert (ledger["runs"][b]["status"], ledger["runs"][b]["reason"]) == ("FAILED", "WARMUP_TIMEOUT")
    assert "attempts" not in ledger["runs"][b]

    assert c.collect(warmup=warmup) == 0, capsys.readouterr().err
    # by the signed run-limits record L5 (2026-11-25): each rerun ran once, in the original order
    assert c.order[5:] == [a, b]
    ledger = c.ledger()
    assert ledger["state"] == "CAPTURE_COMPLETE"
    assert ledger["rerun_order"] == [a, b]
    for rid in (a, b):
        assert [(x["attempt"], x["status"]) for x in ledger["runs"][rid]["attempts"]] == [(1, "FAILED"), (2, "COMPLETE")]

    assert c.collect(warmup=warmup) != 0  # a CAPTURE_COMPLETE campaign is never collected again
    capsys.readouterr()
    assert len(c.order) == 7


def test_rerun_of_3b_after_7b_uses_external3b_name(tmp_path: Path, monkeypatch, capsys) -> None:
    """Record section 6 through L5: the reruns go 7B then 3B (original order); each starts its own
    server and the 3B rerun's requests carry ``external3b``."""
    c = _Campaign(tmp_path, WITH_SWITCH, monkeypatch)
    assert c.collect(warmup=_failing_warmup(c, {1, 3}, _timeout)) == 0, capsys.readouterr().err
    a, b = c.order[1], c.order[3]
    assert c.order[5:] == [a, b]
    assert [c.model(i) for i in range(7)] == ["main7b"] * 3 + ["external3b"] * 2 + ["main7b", "external3b"]
    # by the signed run-limits record L5 (2026-11-25): one server start per rerun, with its own model
    assert c.starts == [("main7b", 11), ("main7b", 11), ("external3b", 11), ("external3b", 11),
                        ("main7b", 11), ("external3b", 11)]
    sent_b = [r["model"] for r in c.engine.requests if str(r["request_id"]).startswith(b)]
    sent_a = [r["model"] for r in c.engine.requests if str(r["request_id"]).startswith(a)]
    assert sent_b and set(sent_b) == {"external3b"}
    assert sent_a and set(sent_a) == {"main7b"}
    assert c.ledger()["rerun_order"] == [a, b]
