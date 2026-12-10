"""``pipeline_v4 wp5-contract --unsupported`` and the release.json report (reviewer ruling 2026-12-10 Q47 (1), Q45 (b)).

Q47 (1): the UNSUPPORTED contract is written by a tool, not by hand: status UNSUPPORTED, the reason taken from the WP5
decision report (its decision code and action text), bound by the report's SHA-256 and by the DEV fit / DEV campaign
digests the FROZEN path binds (DEV fit, DEV ledger; release.json copy and capacity workload where the campaign records
them). The contract keeps exactly ``{"status", "reason"}`` (``pipeline_v4._unsupported_q1``), so the digests are part
of the reason text and of the run record. Refused for an ELIGIBLE decision (the normal path), an INCOMPLETE one, and a
missing or unreadable report; written once; ``freeze`` takes it (no M3 when the fit has no kernel). No re-sign: the
signed WP5 record re-signs only the FROZEN_WP5 row (§4 :123); its UNSUPPORTED rows (§4 :124-125, header :9-10) keep
the status. Q45 (b): wp5-contract reports (never refuses) whether the DEV copy of release.json equals the running
checkout's ``environment/nvidia/release.json`` (release root of ``nvidia_release``, through ``nvidia_replacement``).

Fixture DEV trees only; no FINAL data is read.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import wp5_gates as wg
from tests.analysis import v4_wp5_contract_fixture as fx
from tests.analysis.test_pipeline_v4_cli import FINAL_CONFIG, SEALED, _final_hashes_file
from tests.analysis.test_pipeline_v4_wp5_contract import (  # noqa: F401  (module fixture)
    _argv,
    _freeze_argv,
    _run,
    _sha,
    w,
)
from tests.analysis.v4_dev_tree_fixture import build_dev_tree


def _unsupported_report(w, tmp_path: Path, decision: str = wg.UNSUPPORTED_SUPPORT_OR_TELEMETRY,  # noqa: F811
                        **over) -> tuple[Path, str, dict]:
    outcomes = {g: "PASS" for g in wg.GATES}
    outcomes["G1"] = "FAIL"
    dec = wg.wp5_decision(outcomes, eligible_kernel=True)
    assert dec["decision"] == wg.UNSUPPORTED_SUPPORT_OR_TELEMETRY
    if decision != dec["decision"]:
        dec = {**dec, "decision": decision, "action": wg._ACTIONS.get(decision, "x")}
    ledger = over.pop("ledger_sha256", w.ledger)
    body = fx.decision_report(w.fit, w.fit_sha, ledger, outcomes=outcomes, decision=dec, **over)
    path = tmp_path / "decision.json"
    return path, fx.write_json(path, body), body


def _uargv(w, out: Path, report: Path, sha: str, *extra) -> list:  # noqa: F811
    return [*_argv(w, out, report=report, report_sha=sha), "--unsupported", *extra]


def test_writes_the_unsupported_contract_from_the_decision_report_and_freeze_takes_it(w, capsys, tmp_path):  # noqa: F811
    report, sha, body = _unsupported_report(w, tmp_path)
    code, out, err = _run(_uargv(w, tmp_path / "c", report, sha), capsys)
    assert code == 0, err
    path = tmp_path / "c" / pv4.WP5_CONTRACT_FILE
    contract = json.loads(path.read_text())
    assert set(contract) == {"status", "reason"} and contract["status"] == "UNSUPPORTED"
    pv4._unsupported_q1(contract)  # the freeze's own check of an UNSUPPORTED contract
    reason = contract["reason"]
    assert reason.startswith(f"{wg.UNSUPPORTED_SUPPORT_OR_TELEMETRY}: {body['decision']['action']}")
    for digest in (sha, w.fit_sha, w.ledger, w.recorded["release_json_sha256"], w.recorded["capacity_workload_sha256"]):
        assert digest in reason
    run = json.loads((tmp_path / "c" / pv4.CLI_RUN_FILE).read_text())
    assert run["unsupported"] is True and run["wp5_decision_sha256"] == sha
    assert run["bindings"] == {"wp5_decision_sha256": sha, "dev_fit_sha256": w.fit_sha, "ledger_sha256": w.ledger,
                               "release_json_sha256": w.recorded["release_json_sha256"],
                               "capacity_workload_sha256": w.recorded["capacity_workload_sha256"]}
    assert run["decision"] == wg.UNSUPPORTED_SUPPORT_OR_TELEMETRY
    assert run["release_json_check"]["status"] in ("MATCH", "DIFFERS", "NOT_COMPARED")
    summary = json.loads(out.strip().splitlines()[-1])
    assert summary["wp5_contract_file_sha256"] == _sha(path) and summary["status"] == "UNSUPPORTED"
    # write once
    code, _o, err = _run(_uargv(w, tmp_path / "c", report, sha), capsys)
    assert code == 2 and "refusing to overwrite" in err
    # the 7B freeze takes it: WP5 UNSUPPORTED, nothing compared, G5 NOT_EVALUATED with the reason
    code, _o, err = _run(_freeze_argv(w, path, tmp_path / "freeze"), capsys)
    assert code == 0, err
    frun = json.loads((tmp_path / "freeze" / pv4.CLI_RUN_FILE).read_text())
    assert frun["wp5_contract_dev_check"]["status"] == "NOT_APPLICABLE" and frun["g5_outcome"] == "NOT_EVALUATED"
    assert frun["wp5_contract_file_sha256"] == _sha(path)
    man, _ = pv4._verified_bundle(Path(frun["model_freeze"]["manifest_path"]),
                                  Path(frun["model_freeze"]["receipt_path"]), frun["model_freeze"]["receipt_sha256"])
    assert man.freeze_context.evaluation_policy["queue_policy"]["q1_state_contract"] == contract


def test_end_to_end_no_kernel_decision_to_freeze_without_m3(tmp_path, capsys, monkeypatch):
    """Q47 (1) on the no-kernel path: fit-dev (no eligible kernel) -> decision UNSUPPORTED_NO_ELIGIBLE_KERNEL ->
    wp5-contract --unsupported -> freeze (no M3; M3 status UNSUPPORTED_NO_ELIGIBLE_KERNEL)."""
    tree = build_dev_tree(tmp_path / "t")
    fx.add_wp5_dev_records(tree.campaign)
    monkeypatch.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 1.0})  # no kernel
    code, _ = _run(["fit-dev", "--campaign-dir", tree.campaign, "--asset-root", tree.assets, "--config", tree.config,
                    "--model-id", "main7b", "--out", tmp_path / "fit"], capsys)[:2]
    assert code == 0
    fit_sha = json.loads((tmp_path / "fit" / pv4.CLI_RUN_FILE).read_text())["dev_fit_sha256"]
    fit_path = tmp_path / "fit" / pv4.DEV_FIT_FILE
    ledger = _sha(tree.campaign / "manifest" / "campaign-ledger.json")
    kernel = wg.eligible_kernel_from_dev_fit(fit_path, fit_sha)
    assert kernel["eligible"] is False
    outcomes = {g: "PASS" for g in wg.GATES}
    decision = wg.wp5_decision(outcomes, eligible_kernel=False)
    assert decision["decision"] == wg.UNSUPPORTED_NO_ELIGIBLE_KERNEL
    body = {"schema_version": pv4.WP5_DECISION_SCHEMA, "record": wg.WP5_RECORD, "ledger_sha256": ledger,
            "asset_manifest_sha256": "0" * 64, "gates": {}, "outcomes": outcomes, "eligible_kernel": kernel,
            "decision": decision}
    rep_sha = fx.write_json(tmp_path / "decision.json", body)
    code, _o, err = _run(["wp5-contract", "--unsupported", "--campaign-dir", tree.campaign, "--wp5-decision",
                          tmp_path / "decision.json", "--wp5-decision-sha256", rep_sha, "--dev-fit", fit_path,
                          "--dev-fit-sha256", fit_sha, "--out", tmp_path / "c"], capsys)
    assert code == 0, err
    contract_path = tmp_path / "c" / pv4.WP5_CONTRACT_FILE
    assert json.loads(contract_path.read_text())["reason"].startswith(wg.UNSUPPORTED_NO_ELIGIBLE_KERNEL + ": ")
    code, _o, err = _run(["freeze", "--dev-fit", fit_path, "--dev-fit-sha256", fit_sha, "--wp5-contract",
                          contract_path, "--campaign-dir", tree.campaign, "--asset-root", tree.assets, "--config",
                          tree.config, "--final-config", FINAL_CONFIG,
                          "--final-schedule-hashes", _final_hashes_file(tmp_path / "h.json"),
                          "--sealed-final-inventory-sha256", SEALED, "--out", tmp_path / "freeze"], capsys)
    assert code == 0, err
    frun = json.loads((tmp_path / "freeze" / pv4.CLI_RUN_FILE).read_text())
    man, _ = pv4._verified_bundle(Path(frun["model_freeze"]["manifest_path"]),
                                  Path(frun["model_freeze"]["receipt_path"]), frun["model_freeze"]["receipt_sha256"])
    block = pv4.v4_block(man)
    assert block[pv4.M3_STATUS_KEY]["status"] == pv4.M3_NO_ELIGIBLE_KERNEL
    assert block["wp5_status"]["status"] == "UNSUPPORTED"


def test_dry_run_prints_the_contract_and_writes_nothing(w, capsys, tmp_path):  # noqa: F811
    report, sha, _body = _unsupported_report(w, tmp_path)
    code, out, err = _run(_uargv(w, tmp_path / "c", report, sha, "--dry-run"), capsys)
    assert code == 0, err
    assert not (tmp_path / "c").exists()
    printed = json.loads(next(ln for ln in out.splitlines() if ln.startswith('{"reason"')))
    assert printed["status"] == "UNSUPPORTED" and sha in printed["reason"]
    assert "release_json_check" in err


@pytest.mark.parametrize(("decision", "name"), [(wg.ELIGIBLE, "WP5_DECISION_ELIGIBLE"),
                                                (wg.INCOMPLETE, "WP5_DECISION_INCOMPLETE")])
def test_refuses_an_eligible_or_incomplete_decision(w, capsys, tmp_path, decision, name):  # noqa: F811
    report, sha, _body = _unsupported_report(w, tmp_path, decision=decision)
    code, _o, err = _run(_uargv(w, tmp_path / "c", report, sha), capsys)
    assert code == 2 and name in err and not (tmp_path / "c").exists()


def test_refuses_a_missing_unreadable_or_unbound_report(w, capsys, tmp_path):  # noqa: F811
    code, _o, err = _run(_uargv(w, tmp_path / "c", tmp_path / "absent.json", "0" * 64), capsys)
    assert code == 2 and "WP5_DECISION_UNREADABLE" in err
    (tmp_path / "bad.json").write_text("{not json")
    code, _o, err = _run(_uargv(w, tmp_path / "c", tmp_path / "bad.json", _sha(tmp_path / "bad.json")), capsys)
    assert code == 2 and "WP5_DECISION_UNREADABLE" in err
    report, _sha_ok, _body = _unsupported_report(w, tmp_path)
    code, _o, err = _run(_uargv(w, tmp_path / "c", report, "f" * 64), capsys)
    assert code == 2 and "WP5_DECISION_NOT_BOUND" in err
    other, osha, _b = _unsupported_report(
        w, tmp_path, eligible_kernel={"eligible": True, "winning_family": "x", "dev_fit_sha256": "0" * 64})
    code, _o, err = _run(_uargv(w, tmp_path / "c", other, osha), capsys)
    assert code == 2 and "WP5_DECISION_NOT_BOUND" in err
    ledger, lsha, _b = _unsupported_report(w, tmp_path, ledger_sha256="e" * 64)
    code, _o, err = _run(_uargv(w, tmp_path / "c", ledger, lsha), capsys)
    assert code == 2 and "WP5_DECISION_NOT_BOUND" in err
    assert not (tmp_path / "c").exists()


def test_refuses_a_resign_record_with_unsupported(w, capsys, tmp_path):  # noqa: F811
    report, sha, _body = _unsupported_report(w, tmp_path)
    (tmp_path / "r.md").write_text("x")
    code, _o, err = _run(_uargv(w, tmp_path / "c", report, sha, "--resign-record", tmp_path / "r.md"), capsys)
    assert code == 2 and "--unsupported takes no --resign-record" in err


# --- Q45 (b): the release.json report -------------------------------------------------------------------------------

def test_release_json_check_reports_match_differs_and_never_refuses(w, tmp_path, monkeypatch):  # noqa: F811
    import paper1.nvidia_replacement as nr

    copy = w.recorded["release_json_sha256"]
    root = tmp_path / "root"
    (root / "environment" / "nvidia").mkdir(parents=True)
    (root / "environment" / "nvidia" / "release.json").write_bytes(
        (w.tree.campaign / "manifest" / "release.json").read_bytes())
    monkeypatch.setattr(nr, "_repo_root", lambda: root)
    check = pv4.release_json_check(w.tree.campaign)
    assert check["status"] == "MATCH" and check["campaign_copy_sha256"] == copy == check["checkout_sha256"]
    (root / "environment" / "nvidia" / "release.json").write_text("{}\n")
    check = pv4.release_json_check(w.tree.campaign)
    assert check["status"] == "DIFFERS" and check["checkout_sha256"] == hashlib.sha256(b"{}\n").hexdigest()

    def no_root():
        raise ValueError("RELEASE_ROOT_NOT_FOUND: fixture")

    monkeypatch.setattr(nr, "_repo_root", no_root)
    check = pv4.release_json_check(w.tree.campaign)
    assert check["status"] == "NOT_COMPARED" and "RELEASE_ROOT_NOT_FOUND" in check["reason"]
    check = pv4.release_json_check(tmp_path / "no-campaign")
    assert check["status"] == "NOT_COMPARED" and "WP5_RELEASE_NOT_RECORDED" in check["reason"]


def test_the_frozen_path_dry_run_and_write_report_the_release_check(w, capsys, tmp_path, monkeypatch):  # noqa: F811
    import paper1.nvidia_replacement as nr

    root = tmp_path / "root"
    (root / "environment" / "nvidia").mkdir(parents=True)
    (root / "environment" / "nvidia" / "release.json").write_text("{}\n")
    monkeypatch.setattr(nr, "_repo_root", lambda: root)
    code, out, err = _run(_argv(w, tmp_path / "dry", dry=True), capsys)
    assert code == 0, err  # DIFFERS is reported, never refused
    assert "release_json_check" in err and '"DIFFERS"' in err
    # stdout stays the template rows and the summary line
    assert all(ln.startswith(("| ", "{")) for ln in out.splitlines() if ln.strip())


def test_the_unsupported_decisions_are_wp5_gates_decisions_other_than_eligible_and_incomplete():
    assert set(pv4.WP5_UNSUPPORTED_DECISIONS) == set(wg._ACTIONS) - {wg.ELIGIBLE, wg.INCOMPLETE}
