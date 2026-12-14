"""Reviewer ruling 2026-12-14 item 54 (3): R2 run 3 and T9 print every run's session status, counted per status.

``t9_post_checks.run_session_statuses`` maps each ledger run to the session trace its bundle records
(``raw_evidence.admission_trace_source_path``) and reads that trace's status with
``nvidia_raw_evidence.admission_session_status`` (COLLECTOR_FINAL, SEALED, SEAL_FAILED, SEAL_STALE, UNSEALED);
a FINAL run's bundle is never opened (``FINAL_NOT_OPENED``). The R2 driver prints the same lines after each
campaign's ``stop-owned`` and keeps them in ``session-status.jsonl`` (not an outcomes row: the pinned step order is
unchanged); T9's post-checks print them and keep them in their JSON record. Handmade campaigns only.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.analysis.test_wp5_attest import _campaign
from tests.t3_fake_vllm import t9_post_checks as pc


def _final_entry() -> dict:
    return {"rf": {"run_id": "rf", "model_id": "main7b", "split": "FINAL", "status": "COMPLETE",
                   "bundle_sha256": "0" * 64}}


def test_every_run_gets_its_session_status_and_counts(tmp_path: Path) -> None:
    camp = _campaign(tmp_path, {"r1": {}, "r2": {"seal": False}, "r3": {}}, extra={
        **_final_entry(), "rp": {"run_id": "rp", "model_id": "main7b", "split": "SELECTION", "status": "PARTIAL"}})
    rec = pc.run_session_statuses(camp)
    runs = rec["runs"]
    assert runs["r1"] == {"ledger_status": "COMPLETE", "session": "logs/admission/admission-r1.jsonl",
                          "session_status": "SEALED"}
    assert runs["r2"]["session_status"] == "UNSEALED"
    assert runs["rf"]["session_status"] == pc.FINAL_NOT_OPENED and runs["rf"]["session"] is None
    assert runs["rp"]["session_status"] == pc.NO_BUNDLE
    assert rec["counts"] == {"FINAL_NOT_OPENED": 1, "NO_BUNDLE": 1, "SEALED": 2, "UNSEALED": 1}
    lines = pc.session_status_lines(rec)
    assert lines[-1] == ("SESSION_STATUS_COUNTS nvidia-campaign-v4-dev "
                         '{"FINAL_NOT_OPENED": 1, "NO_BUNDLE": 1, "SEALED": 2, "UNSEALED": 1}')
    assert "SESSION_STATUS nvidia-campaign-v4-dev r2 UNSEALED logs/admission/admission-r2.jsonl" in lines
    assert len(lines) == 6


def test_a_campaign_without_a_ledger_is_reported_not_raised(tmp_path: Path) -> None:
    rec = pc.run_session_statuses(tmp_path / "nothing")
    assert rec["runs"] == {} and rec["counts"] == {} and rec["problem"] == "NO_LEDGER"


def test_the_r2_driver_prints_and_keeps_the_statuses_after_stop_owned(tmp_path: Path, capsys) -> None:
    from tests.test_rehearsal_contingent_stages import DEFAULT_ORDER, _Recorder

    r = _Recorder(tmp_path)
    camp = _campaign(r.root / "src", {"r1": {}, "r2": {"seal": False}})
    (r.root / "nvidia-campaign-v4-dev").rename(r.root / "old-dev")
    camp.rename(r.root / "nvidia-campaign-v4-dev")
    r.all()
    assert r.steps() == DEFAULT_ORDER  # the pinned order does not move
    rows = [json.loads(x) for x in (r.out / "session-status.jsonl").read_text().splitlines()]
    dev = [x for x in rows if x["campaign"] == "nvidia-campaign-v4-dev"]
    assert dev and dev[0]["counts"] == {"SEALED": 1, "UNSEALED": 1} and dev[0]["after_step"].endswith(".stop-owned")
    assert "SESSION_STATUS_COUNTS nvidia-campaign-v4-dev" in capsys.readouterr().out


def test_t9_main_records_and_prints_the_statuses(tmp_path: Path, monkeypatch, capsys) -> None:
    camp = _campaign(tmp_path, {"r1": {}})
    rec = pc.run_session_statuses(camp)
    pc.print_session_statuses(rec)
    out = capsys.readouterr().out
    assert "SESSION_STATUS nvidia-campaign-v4-dev r1 SEALED" in out and "SESSION_STATUS_COUNTS" in out
    import inspect

    src = inspect.getsource(pc.main)
    assert "run_session_statuses(camp)" in src and "print_session_statuses" in src
