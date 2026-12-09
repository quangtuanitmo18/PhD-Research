"""Plan D Task 11: the FINAL run-completeness check on the 3B / E5 schedule (``score_e5_v4``).

Reviewer ruling 2026-12-08 Q33 (g) (batch plan "Round-4 answers"; F9 gap: ``final_run_completeness_v4``
covered the 7B schedule only, "E5/3B coverage goes into Plan D Task 11"). The same four refusals as the 7B
check, at the FINAL-opening tool, before any E5 scoring: a bundle outside the frozen 3B FINAL schedule (run
id or schedule SHA-256), a ledger whose SHA-256 is not the opened one, ``frozen_final_runs_not_given`` not
equal to the ledger's non-COMPLETE E5 runs, and the loss reason of each missing run in the report.
Batch plan A5; record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26 (rulings Q27, Q33).

Synthetic DEV trees and FINAL fixture bundles only (the ``world`` / ``e5_world`` fixtures of
``test_pipeline_v4_evaluate``); ledgers are fixture files. No FINAL or sealed-final data.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.main import service_model as sm
from analysis.main.evaluate import canonical_schedule_rows_sha256
from tests.analysis.test_pipeline_v4_evaluate import e5_world, world  # noqa: F401 (fixtures)


def _ledger(tmp_path: Path, man3, *, not_complete: dict[str, str], drop: tuple[str, ...] = (),
            extra: dict[str, dict] | None = None) -> tuple[Path, str]:
    runs = {}
    for rid in sorted(pv4.final_schedule_runs_v4(man3)):
        if rid in drop:
            continue
        status, reason = ("COMPLETE", None) if rid not in not_complete else ("FAILED", not_complete[rid])
        runs[rid] = {"run_id": rid, "model_id": "external3b", "split": "FINAL", "status": status, "reason": reason}
    runs.update(extra or {})
    camp = tmp_path / "campaign"
    (camp / "manifest").mkdir(parents=True)
    path = camp / "manifest" / "campaign-ledger.json"
    path.write_text(json.dumps({"campaign_id": "fixture", "runs": runs}, sort_keys=True), encoding="utf-8")
    return camp, hashlib.sha256(path.read_bytes()).hexdigest()


def _missing(e5) -> list[str]:
    given = {b["run_id"] for b in e5["bundles"]}
    return sorted(set(pv4.final_schedule_runs_v4(e5["man3"])) - given)


def _score(world, e5, camp, sha, bundles=None, man3="default"):  # noqa: F811
    m3 = e5["man3"] if man3 == "default" else man3
    return pv4.score_e5_v4(world["man"], m3, e5["bundles"] if bundles is None else bundles, campaign_dir=camp,
                           expected_ledger_sha256=sha, expected_sha256_7b=world["man"].manifest_sha256,
                           expected_sha256_3b=None if m3 is None else m3.manifest_sha256)


def test_e5_schedule_is_e5_only_and_some_runs_are_not_given(e5_world):  # noqa: F811
    frozen = pv4.final_schedule_runs_v4(e5_world["man3"])
    assert frozen and all("-external3b-E5-" in rid for rid in frozen)
    assert _missing(e5_world)  # the fixture gives three seeds of the E5 schedule


def test_score_e5_consistent_carries_the_check_and_each_loss_reason(world, e5_world, tmp_path):  # noqa: F811
    missing = _missing(e5_world)
    reasons = {rid: f"fixture loss {i}" for i, rid in enumerate(missing)}
    camp, sha = _ledger(tmp_path, e5_world["man3"], not_complete=reasons)
    out = _score(world, e5_world, camp, sha)
    assert out["status"] == "EVALUATED"
    chk = out["final_run_completeness"]
    assert chk["status"] == "CONSISTENT" and chk["ledger_sha256"] == sha
    assert {r: v["loss_reason"] for r, v in chk["runs_not_given"].items()} == reasons
    assert out["frozen_final_runs_not_given"] == missing
    assert sorted(out["measured"]) == sorted(b["run_id"] for b in e5_world["bundles"])


def test_score_e5_refuses_before_scoring(world, e5_world, tmp_path, monkeypatch):  # noqa: F811
    missing = _missing(e5_world)
    called: list[int] = []
    monkeypatch.setattr(pv4, "evaluate_e5_v4", lambda *a, **k: called.append(1) or {})
    # 1. a not-given run the ledger records COMPLETE
    camp, sha = _ledger(tmp_path / "a", e5_world["man3"], not_complete={r: "x" for r in missing[1:]})
    with pytest.raises(pv4.FinalRunCompletenessError, match=missing[0]):
        _score(world, e5_world, camp, sha)
    # 2. a given run the ledger records not COMPLETE
    given = e5_world["bundles"][0]["run_id"]
    camp, sha = _ledger(tmp_path / "b", e5_world["man3"], not_complete={**{r: "x" for r in missing}, given: "y"})
    with pytest.raises(pv4.FinalRunCompletenessError, match=given):
        _score(world, e5_world, camp, sha)
    # 3. the ledger is not the opened one, or misses a frozen run, or holds a foreign E5 run
    camp, _ = _ledger(tmp_path / "c", e5_world["man3"], not_complete={r: "x" for r in missing})
    with pytest.raises(pv4.FinalRunCompletenessError, match="SHA-256"):
        _score(world, e5_world, camp, "0" * 64)
    camp, sha = _ledger(tmp_path / "d", e5_world["man3"], not_complete={r: "x" for r in missing[1:]},
                        drop=(missing[0],))
    with pytest.raises(pv4.FinalRunCompletenessError, match="ledger"):
        _score(world, e5_world, camp, sha)
    foreign = {"foreign-e5": {"run_id": "foreign-e5", "model_id": "external3b", "split": "FINAL",
                              "status": "COMPLETE", "reason": None}}
    camp, sha = _ledger(tmp_path / "e", e5_world["man3"], not_complete={r: "x" for r in missing}, extra=foreign)
    with pytest.raises(pv4.FinalRunCompletenessError, match="foreign-e5"):
        _score(world, e5_world, camp, sha)
    # 4. a bundle outside the frozen E5 schedule: run id, or schedule SHA-256
    camp, sha = _ledger(tmp_path / "f", e5_world["man3"], not_complete={r: "x" for r in missing})
    stray = {**e5_world["bundles"][0], "run_id": "not-a-frozen-e5-run"}
    with pytest.raises(pv4.FinalRunCompletenessError, match="not-a-frozen-e5-run"):
        _score(world, e5_world, camp, sha, bundles=[*e5_world["bundles"], stray])
    b0 = e5_world["bundles"][0]
    sched = [dict(s) for s in b0["planned_schedule"]]
    sched[0]["planned_offset_s"] += 0.5
    moved = {**b0, "planned_schedule": sched, "schedule_sha256": canonical_schedule_rows_sha256(sched)}
    with pytest.raises(pv4.FinalRunCompletenessError, match="schedule"):
        _score(world, e5_world, camp, sha, bundles=[moved, *e5_world["bundles"][1:]])
    # a 7B bundle is outside the 3B schedule too
    with pytest.raises(pv4.FinalRunCompletenessError, match="frozen FINAL schedule"):
        _score(world, e5_world, camp, sha, bundles=[*e5_world["bundles"], world["bundles"][0]])
    assert called == []  # every refusal came before any E5 scoring


def test_score_e5_verifies_the_3b_manifest_before_reading_the_ledger(world, e5_world, tmp_path):  # noqa: F811
    camp, sha = _ledger(tmp_path, e5_world["man3"], not_complete={r: "x" for r in _missing(e5_world)})
    with pytest.raises(sm.ManifestIntegrityError):
        pv4.score_e5_v4(world["man"], e5_world["man3"], e5_world["bundles"], campaign_dir=camp,
                        expected_ledger_sha256=sha, expected_sha256_7b=world["man"].manifest_sha256,
                        expected_sha256_3b="0" * 64)


def test_score_e5_without_a_3b_freeze(world, e5_world, tmp_path):  # noqa: F811
    camp, sha = _ledger(tmp_path, e5_world["man3"], not_complete={})
    out = _score(world, e5_world, camp, sha, bundles=[], man3=None)
    assert out == {"status": "NOT_EVALUATED", "reason": "3B MF not frozen"}
    # E5 is not opened without a verified 3B freeze (record §6A.5): E5 bundles without one are refused
    with pytest.raises(pv4.FinalRunCompletenessError, match="3B"):
        _score(world, e5_world, camp, sha, man3=None)


def test_score_e5_refuses_a_report_whose_runs_differ_from_the_given_bundles(world, e5_world, tmp_path,  # noqa: F811
                                                                             monkeypatch):
    missing = _missing(e5_world)
    camp, sha = _ledger(tmp_path, e5_world["man3"], not_complete={r: "x" for r in missing})
    real = pv4.evaluate_e5_v4

    def drop_one(*a, **k):
        rep = real(*a, **k)
        return {**rep, "measured": dict(list(rep["measured"].items())[1:])}

    monkeypatch.setattr(pv4, "evaluate_e5_v4", drop_one)
    with pytest.raises(pv4.FinalRunCompletenessError, match="measured"):
        _score(world, e5_world, camp, sha)
