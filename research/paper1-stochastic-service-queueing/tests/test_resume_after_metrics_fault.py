"""C11 decision tree (review of 33f2681): what resume does after a /metrics-style fault, on the Mac fixture.

T9 on image 2h: a ``/metrics`` HTTP 500 in the middle of collect ended it with ``collect failed:
HTTPError`` and left the ledger in ``COLLECTING`` with the cut run ``STARTED`` / ``in_progress``; export
refuses that ledger (``tests/test_export_refuses_started_run.py``). Here the same shape is made by a drain
probe (a ``/metrics`` reader) that raises ``HTTPError`` once, on the second run, through the real CLI on a
real v4 pilot campaign (fixture). No src change.

(a) resume under the same main authorization: the cut run becomes PARTIAL (never re-run), the remaining
    run runs, and export succeeds.
(b) close-out without running more: a second main authorization with a tiny cap is refused at resume
    (authorization drift), and with the signed authorization the budget check comes before the STARTED
    run is marked, so a spent cap would leave the ledger as it was. Neither path closes the campaign.
    The refused attempt changes nothing: resume under the signed authorization still works after it.

The fixture's engine is healthy on resume. Whether the real engine is healthy after a real fault is the
operator's call at C11 (step 2 of the decision tree), not something this test can show.
"""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path

from paper1 import nvidia_commands as cmds
from paper1.nvidia_evidence import canonical_sha256
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    _drain_runner,
    collect_hooks,
    seat_and_freeze,
)

N_RUNS = 3  # first completes, second is cut by the fault, third is left for the resume


def _faulted(tmp_path: Path, capsys):
    """Freeze, collect three runs with a /metrics fault on the second; return what the tests need."""
    seeded, pilot, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    config_path = pilot / "manifest" / "runtime-config.json"
    cfg = json.loads(config_path.read_text())
    cfg["run_ids"] = [r.run_id for r in runs][:N_RUNS]
    config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n")

    drained: list[str] = []

    def faulty_drain(run_id: str, timeout: float) -> dict:
        drained.append(run_id)
        if len(drained) == 2:
            raise urllib.error.HTTPError("http://127.0.0.1:8000/metrics", 500, "Internal Server Error", None, None)
        return _drain_runner(run_id, timeout)

    # As the guide's C8: a signed authorization payload (not the manifest) is what collect gets.
    main_manifest = json.loads((pilot / "manifest" / "main-manifest.json").read_text())
    auth = _authorization(cmds.verify_manifest_integrity(
        main_manifest, campaign_id=PILOT, require_main_schema=True, expected_stage_scope="main"))
    signed_auth = pilot / "manifest" / "main-authorization.json"
    signed_auth.write_text(json.dumps(auth, indent=2, sort_keys=True) + "\n")

    def collect(manifest: Path, drain=_drain_runner) -> int:
        h = collect_hooks(seeded, pilot, runs, hooks, FakeEngine(trace_path), SamplerLog())
        h["drain_runner"] = drain
        return cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(seeded.root),
                                   "--manifest", str(manifest)], runtime_hooks=h)

    assert collect(signed_auth, faulty_drain) == 2
    err = capsys.readouterr().err
    assert "collect failed: HTTPError: HTTP Error 500" in err

    ledger_path = pilot / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    cut = drained[1]
    # The T9 shape: campaign COLLECTING, cut run STARTED / in_progress, one run done, one not started.
    assert ledger["state"] == "COLLECTING"
    statuses = {rid: e["status"] for rid, e in ledger["runs"].items()}
    assert statuses[cut] == "STARTED" and ledger["runs"][cut]["reason"] == "in_progress"
    assert sorted(statuses.values()) == ["COMPLETE", "PLANNED_NOT_STARTED", "STARTED"]
    assert ledger["authorization_sha256"] == canonical_sha256(auth)
    return seeded, pilot, ledger_path, cut, collect, signed_auth


def _authorization(manifest_sha256: str, **change) -> dict:
    """The shape of prepare-operator-inputs' main-authorization request, as signed at C8."""
    return {"schema_version": "paper1-nvidia-authorization-v1", "campaign_id": PILOT, "run_scope": PILOT,
            "stage_scope": "main", "manifest_sha256": manifest_sha256, "max_seconds": 3600.0, "max_usd": 25.0,
            "operator_cost_approved": True, "hourly_rate_usd": 1.99,
            "signed_by": "fixture signer", **change}


def _export(root: Path, dest: Path) -> int:
    return cmds.campaign_main(["export", "--campaign", PILOT, "--root", str(root), "--destination", str(dest)],
                              runtime_hooks={"test_allow_target_overrides": True})


def test_a_resume_after_a_metrics_fault_cuts_the_run_runs_the_rest_and_exports(tmp_path: Path, capsys) -> None:
    seeded, _pilot, ledger_path, cut, collect, signed_auth = _faulted(tmp_path, capsys)
    before = json.loads(ledger_path.read_text())
    remaining = [rid for rid, e in before["runs"].items() if e["status"] == "PLANNED_NOT_STARTED"]

    rc = collect(signed_auth)
    err = capsys.readouterr().err
    after = json.loads(ledger_path.read_text())
    # O2: a campaign with a PARTIAL run does not end CAPTURE_COMPLETE, so collect says so with rc 2.
    assert rc == 2 and "CAMPAIGN_NOT_COMPLETE" in err, err
    assert (after["runs"][cut]["status"], after["runs"][cut]["reason"]) == ("PARTIAL", "previously_started_unclean_exit")
    assert all(after["runs"][rid]["status"] == "COMPLETE" for rid in remaining)
    assert after["state"] != "COLLECTING"
    # The run done before the fault is untouched.
    done_before = [rid for rid, e in before["runs"].items() if e["status"] == "COMPLETE"]
    assert all(after["runs"][rid] == before["runs"][rid] for rid in done_before)

    assert _export(seeded.root, tmp_path / "export") == 0, capsys.readouterr().err
    assert len(list((tmp_path / "export").glob("*.tar"))) == 1


def test_b_a_second_tiny_cap_authorization_is_refused_at_resume(tmp_path: Path, capsys) -> None:
    seeded, _pilot, ledger_path, cut, collect, signed_auth = _faulted(tmp_path, capsys)
    before = ledger_path.read_text()

    signed = json.loads(signed_auth.read_text())
    tiny = {**signed, "max_seconds": 1e-9, "max_usd": 1e-9, "execution_id": "close-out-tiny-cap"}
    tiny_path = tmp_path / "close-out-authorization.json"
    tiny_path.write_text(json.dumps(tiny, indent=2, sort_keys=True) + "\n")

    assert collect(tiny_path) == 2
    err = capsys.readouterr().err
    assert "authorization_sha256 drift detected on resume" in err, err
    assert ledger_path.read_text() == before  # nothing marked, nothing run
    assert _export(seeded.root, tmp_path / "export") == 2
    capsys.readouterr()

    # The refused attempt leaves the campaign resumable under the signed authorization (path (a)).
    assert collect(signed_auth) == 2
    assert "CAMPAIGN_NOT_COMPLETE" in capsys.readouterr().err
    assert json.loads(ledger_path.read_text())["runs"][cut]["status"] == "PARTIAL"
    assert _export(seeded.root, tmp_path / "export-after") == 0


def test_b_the_budget_check_comes_before_the_started_run_is_marked(tmp_path: Path, capsys, monkeypatch) -> None:
    """Even under the signed authorization, a cap already spent stops resume before the STARTED run is
    marked PARTIAL, so a tiny cap could not close the campaign either."""
    from paper1.nvidia_runtime import BudgetExceededError, BudgetWatchdog

    seeded, _pilot, ledger_path, cut, collect, signed_auth = _faulted(tmp_path, capsys)
    before = json.loads(ledger_path.read_text())

    def spent(self, phase: str, **_kw):
        raise BudgetExceededError(f"cap spent at phase={phase} (test)")

    monkeypatch.setattr(BudgetWatchdog, "check_and_advance", spent)
    assert collect(signed_auth) == 2
    err = capsys.readouterr().err
    assert "BudgetExceededError" in err, err
    after = json.loads(ledger_path.read_text())
    assert after["state"] == "COLLECTING"
    assert (after["runs"][cut]["status"], after["runs"][cut]["reason"]) == ("STARTED", "in_progress")
    assert {r: e["status"] for r, e in after["runs"].items()} == {r: e["status"] for r, e in before["runs"].items()}
    monkeypatch.undo()
    assert _export(seeded.root, tmp_path / "export") == 2



def test_incident_copy_step_verify_measurement_only_reads_the_faulted_ledger_without_changing_it(
        tmp_path: Path, capsys) -> None:
    """Step 4 of the C11 tree runs ``verify --measurement-only`` on the faulted campaign before the tar."""
    seeded, _pilot, ledger_path, _cut, _collect, _signed = _faulted(tmp_path, capsys)
    before = ledger_path.read_text()
    rc = cmds.campaign_main(["verify", "--campaign", PILOT, "--root", str(seeded.root), "--measurement-only"],
                            runtime_hooks={"test_allow_target_overrides": True})
    assert rc == 0, capsys.readouterr().err
    assert ledger_path.read_text() == before
