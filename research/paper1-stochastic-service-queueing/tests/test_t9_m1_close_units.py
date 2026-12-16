"""M1 close-unit expectation (reviewer round 28 B): expected = collect steps that ended normally, read from
each step's own log; SIGKILL and "collect failed" steps write 0 close units; no run unit is left uncovered."""

from __future__ import annotations

import json
import os
from pathlib import Path

from tests.t3_fake_vllm import t9_post_checks as pc

STEPS = ("c1", "c2", "kill", "resume", "fault")
NORMAL = "rc=2\n\ncollect refused: CAMPAIGN_NOT_COMPLETE: final campaign state PARTIAL\n"
LOGS = {"c1": "rc=143\n\ncollect stopped: SIGNAL_TERMINATED\n", "c2": NORMAL, "kill": "rc=-9\n\n",
        "resume": NORMAL, "fault": "rc=2\n\ncollect failed: HTTPError: HTTP Error 500\n"}


def _log(logs: Path, name: str, end: float) -> None:
    path = logs / f"{name}.log"
    path.write_text(LOGS[name], encoding="utf-8")
    os.utime(path, (end, end))


def _fixture(tmp_path: Path, units: list[tuple[int, str | None, float]], ends: dict[str, float],
             skip: tuple[str, ...] = ()):
    logs = tmp_path / "logs"
    logs.mkdir()
    for name, end in ends.items():
        if name not in skip:
            _log(logs, name, end)
    spool = tmp_path / "spool"
    spool.mkdir()
    for seq, run_id, mtime in units:
        inv = spool / f"{seq:04d}-x.inventory.json"
        inv.write_text(json.dumps({"seq": seq, "run_id": run_id}), encoding="utf-8")
        os.utime(inv, (mtime, mtime))
    return spool, logs


ENDS = {"c1": 100.0, "c2": 200.0, "kill": 300.0, "resume": 400.0, "fault": 500.0}
# c1: run+close; c2: close only; kill: nothing; resume: run+close; fault: nothing
GOOD = [(1, "r1", 90.0), (2, None, 95.0), (3, None, 190.0), (4, "r2", 380.0), (5, None, 390.0)]


def _run(tmp_path, monkeypatch, units, ends=ENDS, skip=()):
    monkeypatch.setattr("paper1.nvidia_spool.verify_spool", lambda _d: {"status": "SPOOL_VERIFIED"})
    spool, logs = _fixture(tmp_path, units, ends, skip)
    return pc.m1_spool(spool, {"runs": {}}, logs, step_names=STEPS)


def test_classify() -> None:
    assert [pc.classify_collect_log(LOGS[n]) for n in STEPS] == ["normal", "normal", "sigkill", "normal", "failed"]


def test_expected_is_normal_steps_read_from_logs(tmp_path, monkeypatch) -> None:
    ok, rec = _run(tmp_path, monkeypatch, GOOD)
    assert ok is True, rec
    assert rec["expected_close_units"] == 3 == rec["close_units"]


def test_close_unit_in_failed_step_is_named(tmp_path, monkeypatch) -> None:
    ok, rec = _run(tmp_path, monkeypatch, [*GOOD, (6, None, 450.0)])
    assert ok is False and rec["close_units_in_failed_steps"] == {"fault": [6]}


def test_close_unit_in_sigkill_step_is_named(tmp_path, monkeypatch) -> None:
    units = [(1, "r1", 90.0), (2, None, 95.0), (3, None, 190.0), (4, None, 250.0), (5, "r2", 380.0), (6, None, 390.0)]
    ok, rec = _run(tmp_path, monkeypatch, units)
    assert ok is False and rec["close_units_in_failed_steps"] == {"kill": [4]}


def test_a_missing_log_fails_and_names_it(tmp_path, monkeypatch) -> None:
    ok, rec = _run(tmp_path, monkeypatch, GOOD, skip=("resume",))
    assert ok is False and rec["missing_logs"] == ["resume"]


def test_no_logs_dir_fails(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("paper1.nvidia_spool.verify_spool", lambda _d: {"status": "SPOOL_VERIFIED"})
    spool, _ = _fixture(tmp_path, GOOD, ENDS)
    ok, rec = pc.m1_spool(spool, {"runs": {}}, None, step_names=STEPS)
    assert ok is False and rec["missing_logs"] == list(STEPS)


def test_run_unit_after_the_last_close_fails(tmp_path, monkeypatch) -> None:
    ok, rec = _run(tmp_path, monkeypatch, [*GOOD[:3], (4, "r2", 380.0)])
    assert ok is False and rec["run_units_after_last_close"] == [4]


def test_unit_newer_than_every_log_is_unattributed(tmp_path, monkeypatch) -> None:
    ok, rec = _run(tmp_path, monkeypatch, [*GOOD, (6, None, 900.0)])
    assert ok is False and rec["unattributed_units"] == [6]


def test_unverified_spool_fails(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("paper1.nvidia_spool.verify_spool", lambda _d: {"status": "SPOOL_BAD"})
    spool, logs = _fixture(tmp_path, GOOD, ENDS)
    ok, rec = pc.m1_spool(spool, {"runs": {}}, logs, step_names=STEPS)
    assert ok is False and rec["verify_status"] == "SPOOL_BAD"
