"""Reviewer ruling 2026-12-14 item 52: the no-eligible-kernel path end to end with the real tools.

``s11_v4.run_world(wp5="gates")`` on a small W3 world tree whose 7B DEV fit has no eligible kernel (kernel selection
evaluated, every family refused by a mean-preservation check forced to fail: select_service_family_v4 step 3):
``fit-dev`` -> ``wp5_attest`` G3 / G6 (NOT_EVALUATED, NO_ELIGIBLE_KERNEL, bound to the DEV fit) and G7 -> ``wp5_gates``
(UNSUPPORTED_NO_ELIGIBLE_KERNEL, not INCOMPLETE) -> ``pipeline_v4 wp5-contract --unsupported`` -> ``freeze`` (no M3)
-> ``evaluate`` (the 3B model is not frozen: no 7B family to carry). G1 and G4 are the labelled stand-ins of the
gates mode (``s11_v4.STANDINS_LEFT``). Synthetic rehearsal data only; FINAL is opened once by ``evaluate``'s gate.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import wp5_attest as wa
from analysis.preregistered import wp5_gates as wg
from analysis.rehearsal import s11_v4 as s11
from analysis.rehearsal import worlds_v4 as wv

SMALL = {"*": 40}  # provisional G3 support 2 at this size, so G3 does not FAIL and the decision is the no-kernel one


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    mp.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})  # no eligible kernel
    try:
        world = wv.make_reference_worlds(moment_sample=20_000)["W3"]
        root = home / "paper1-results" / "rehearsal" / "w3-no-kernel"
        try:
            out, refused = s11.run_world(world, root, design="reference", sizes=SMALL, wp5="gates"), None
        except s11.WorldRunRefused as exc:
            out, refused = exc.partial, exc
    finally:
        mp.undo()
    return out, refused


def test_the_chain_runs_from_the_no_kernel_fit_to_evaluate(ran):
    out, refused = ran
    assert refused is None, (refused, [(s["cmd"], s["exit_code"]) for s in out["steps"]])
    assert out["eligible_kernel"] is False
    assert [s["cmd"] for s in out["steps"]] == ["fit-dev", "wp5-attest G3", "wp5-attest G6", "wp5-attest G7",
                                                "wp5-gates", "wp5-contract", "freeze", "evaluate"]
    assert "--unsupported" in out["steps"][5]["argv"] and "--external3b-not-frozen" in out["steps"][7]["argv"]


@pytest.mark.parametrize("gate", ["G3", "G6"])
def test_wp5_attest_writes_not_evaluated_no_eligible_kernel_bound_to_the_fit(ran, gate):
    out, _r = ran
    body = json.loads(Path(next(s["out"] for s in out["steps"] if s["cmd"] == f"wp5-attest {gate}")).read_text())
    assert body["outcome"] == wa.NOT_EVALUATED and body["reason"] == wa.NO_ELIGIBLE_KERNEL
    assert body["dev_fit_sha256"] == out["fit_7b"]["dev_fit_sha256"]


def test_the_decision_is_unsupported_no_eligible_kernel_never_incomplete(ran):
    out, _r = ran
    report = json.loads(Path(out["wp5_decision_path"]).read_text())
    dec = report["decision"]
    assert out["wp5_decision"] == dec["decision"] == wg.UNSUPPORTED_NO_ELIGIBLE_KERNEL
    assert dec["missing_gates"] == [] and dec["not_evaluated_no_eligible_kernel"] == ["G3", "G6"]
    assert report["outcomes"]["G2"] in ("PASS", "FAIL", "INCONCLUSIVE")  # G2 computed
    assert report["gates"]["G3"]["support"]["max_supported_c_adm"] >= 1  # G3 support computed
    assert report["outcomes"]["G7"] == "PASS"  # G7 computed by wp5-attest


def test_the_unsupported_contract_and_the_freeze_without_m3(ran):
    out, _r = ran
    contract = json.loads(Path(out["wp5_contract_path"]).read_text())
    assert contract["status"] == "UNSUPPORTED" and contract["reason"].startswith(f"{pv4.WP5_REHEARSAL_REASON_PREFIX}: {wg.UNSUPPORTED_NO_ELIGIBLE_KERNEL}: ")
    mf = out["freeze_7b"]["model_freeze"]
    man, _ = pv4._verified_bundle(Path(mf["manifest_path"]), Path(mf["receipt_path"]), mf["receipt_sha256"])
    block = pv4.v4_block(man)
    assert man.service_model is None and block[pv4.M3_STATUS_KEY]["status"] == pv4.M3_NO_ELIGIBLE_KERNEL
    assert block["wp5_status"]["status"] == "UNSUPPORTED"


def test_evaluate_opens_final_once(ran):
    out, _r = ran
    lines = [json.loads(x) for x in Path(out["opening_log"]).read_text().splitlines() if x.strip()]
    assert [ln["event"] for ln in lines] == ["OPENED"]
    assert Path(out["final_report_path"]).is_file() and Path(out["e5_report_path"]).is_file()
