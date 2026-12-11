"""Reviewer ruling 2026-12-10 Q47 (2): the ELIGIBLE branch on the world tree.

``s11_v4.run_world(wp5="gates")``: the DEV tree with the WP5 records (``v4_tree.write_world_tree(wp5_records=True)``)
-> ``fit-dev`` -> ``wp5_attest`` G3 dry run, G6, G7 (reviewer ruling 2026-12-11 round 11 point 5) -> the real ``wp5_gates``
CLI (G2 and G3 support from the tree; G1 and G4 from stand-in files labelled ``REHEARSAL_NOT_AN_ATTESTATION``, the
gates the world tree has no input for) -> ``pipeline_v4 wp5-contract --rehearsal``
(dry run, re-sign record with the stand-in signer ``REHEARSAL_NOT_A_SIGNATURE``, write) -> ``freeze`` with that
contract -> ``fit-dev`` 3B -> ``freeze-3b`` -> ``evaluate`` -> ``display_v4.render_all``.

World and size: ``WORLD`` at ``SIZES`` (see the module constants for why they pass G3). Synthetic data only. The
default mode (``wp5="synthetic"``) is covered unchanged by ``test_s11_v4_run_world.py``.

Runtime: the five ``ran`` tests share one world run of about 55 minutes on the Mac (measured 2026-12-10), so they
are marked ``slow`` (tests/conftest.py policy): left out of routine runs, run when this file is named on the command
line and always with ``--gate``. They are never skipped. The two tree tests at the end are routine.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.rehearsal import s11_v4 as s11
from analysis.rehearsal import v4_tree as vt
from analysis.rehearsal import worlds_v4 as wv

WORLD = "W3"
DESIGN = "reference"
# The reference design's DEV sizes (CL-MIX1 K01 2 000, other CL-MIX1 1 000, OPEN-DEV 2 000 per run): G3 support
# reaches K = 16 on the winning kernel's fit rows (>= N_MIN = 100 NATURAL_EOS TRAIN rows at every c_adm level 1..16).
# Every other stage (SELECTION CL, E1, 3B, FINAL) at 40 attempts per run, as the default-mode test.
SIZES = {"CL-MIX1:K01": 2000, "CL-MIX1": 1000, "OPEN-DEV": 2000, "*": 40}
COMMIT = "0123456789abcdef0123456789abcdef01234567"  # code_commit of the rehearsal re-sign record (a fixture value)


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    mp = pytest.MonkeyPatch()
    mp.setenv("HOME", str(home))
    try:
        world = wv.make_reference_worlds(moment_sample=20_000)[WORLD]
        root = home / "paper1-results" / "rehearsal" / "w3-gates"
        try:
            out, refused = s11.run_world(world, root, design=DESIGN, sizes=SIZES, wp5="gates", code_commit=COMMIT), None
        except s11.WorldRunRefused as exc:
            out, refused = exc.partial, exc
    finally:
        mp.undo()
    return out, refused


@pytest.mark.slow
def test_gates_mode_runs_the_real_gates_writer_and_chain(ran):
    out, refused = ran
    assert refused is None, refused and refused.stderr
    # reviewer ruling 2026-12-11 round 11 point 5: G3, G6 and G7 by wp5-attest before the gates CLI
    assert [s["cmd"] for s in out["steps"]] == ["fit-dev", "wp5-attest G3", "wp5-attest G6", "wp5-attest G7",
                                               "wp5-gates", "wp5-contract --dry-run", "wp5-contract",
                                               "freeze", "fit-dev", "freeze-3b", "evaluate"]
    assert all(s["exit_code"] == 0 for s in out["steps"])
    assert all("--rehearsal" in s["argv"] for s in out["steps"])
    assert out["wp5_mode"] == "gates"


@pytest.mark.slow
def test_the_decision_is_eligible_from_the_tree_and_labelled_standins(ran):
    from analysis.preregistered import wp5_gates as wg

    out, _refused = ran
    report = json.loads(Path(out["wp5_decision_path"]).read_text())
    assert report["decision"]["decision"] == wg.ELIGIBLE == out["wp5_decision"]
    assert report["rehearsal"] is True
    g2, g3 = report["gates"]["G2"], report["gates"]["G3"]
    assert g2["outcome"] == "PASS" and g2["K"] == 16 and g2["k_origin"] == "CONFIGURED" and not g2["rejected_runs"]
    support = g3["support"]
    assert support["support_basis"] == wg.G3_WINNER_BASIS and support["provisional"] is False
    assert support["max_supported_c_adm"] == 16
    assert all(support["counts"][str(c)] >= wg.N_MIN for c in range(1, 17))
    # reviewer ruling 2026-12-11 round 11 point 5: the G3 dry run, G6 and G7 are computed by wp5-attest; the labelled
    # stand-ins remain only for G1 and G4 (s11.STANDINS_LEFT: the world tree has no input for them)
    from analysis.preregistered import wp5_attest as wa

    assert g3["outcome"] == "PASS" and g3["dry_run"]["note"] == wa.NOTE_TEXT["G3"]
    for gate in ("G6", "G7"):
        assert report["gates"][gate]["note"] == wa.NOTE_TEXT[gate] and report["gates"][gate]["outcome"] == "PASS"
    for gate in ("G1", "G4"):
        assert report["gates"][gate]["note"] == s11.STANDIN_NOTE and report["gates"][gate]["outcome"] == "PASS"
    assert sorted(out["wp5_standins_left"]) == ["G1", "G4"] == sorted(s11.STANDINS_LEFT)
    g6 = json.loads(Path(report["gates"]["G6"]["path"]).read_text())
    assert g6["rehearsal"] is True and all(r["blocks"] >= 2 for r in g6["checks"]["drift_table"].values())
    assert report["eligible_kernel"]["dev_fit_sha256"] == out["fit_7b"]["dev_fit_sha256"]


@pytest.mark.slow
def test_the_contract_is_the_writers_rehearsal_contract_not_synthetic(ran):
    from analysis.preregistered.wp5_contract import validate_frozen_wp5_contract

    out, _refused = ran
    contract = json.loads(Path(out["wp5_contract_path"]).read_text())
    assert Path(out["wp5_contract_path"]).name == pv4.WP5_CONTRACT_FILE
    assert "synthetic" not in contract and "synthetic_note" not in contract and out["wp5_contract_synthetic"] is False
    assert contract["rehearsal"] is True and out["wp5_contract_rehearsal"] is True
    assert contract["status"] == "FROZEN_WP5" and contract["K"] == 16 and contract["max_supported_c_adm"] == 16
    validate_frozen_wp5_contract(contract, kernel_uses_q_adm=False)
    record = Path(out["wp5_resign_record"])
    assert "| Researcher | REHEARSAL_NOT_A_SIGNATURE |" in record.read_text()
    assert "docs/decisions" not in str(record)
    written = out["wp5_contract_run"]
    assert written["resign_signoff"]["signer"] == "REHEARSAL_NOT_A_SIGNATURE"
    assert written["contract_sha256"] == contract["contract_sha256"]
    import hashlib

    assert contract["calibration_provenance"]["decision_record_sha256"] == hashlib.sha256(record.read_bytes()).hexdigest()
    prov = contract["calibration_provenance"]
    dev = Path(out["trees"]["dev"]["campaign_dir"])
    assert prov["release_json_sha256"] == hashlib.sha256((dev / vt.RELEASE_COPY).read_bytes()).hexdigest()
    assert vt.WP5_RECORDS_LABEL in (dev / vt.RELEASE_COPY).read_text()


@pytest.mark.slow
def test_freeze_takes_the_written_contract_and_matches_the_dev_records(ran):
    import hashlib

    out, _refused = ran
    frz = out["freeze_7b"]
    assert frz["wp5_contract_dev_check"]["status"] == "MATCH"
    assert frz["wp5_contract_file_sha256"] == hashlib.sha256(Path(out["wp5_contract_path"]).read_bytes()).hexdigest()
    assert frz["g5_report"] is not None  # Q7 order: G5 runs only on a FROZEN_WP5 contract
    contract = json.loads(Path(out["wp5_contract_path"]).read_text())
    assert contract["contract_sha256"] in Path(frz["model_freeze"]["manifest_path"]).read_text()


@pytest.mark.slow
def test_evaluate_and_render_all_with_exactly_one_opening(ran):
    out, refused = ran
    assert refused is None, refused and refused.stderr
    lines = [json.loads(x) for x in Path(out["opening_log"]).read_text().splitlines()]
    assert [line["event"] for line in lines] == ["OPENED"]
    assert out["display"] and all(Path(out["display_dir"], n).is_file() for n in out["display"])
    rep5 = json.loads(Path(out["e5_report_path"]).read_text())
    assert rep5["status"] == "EVALUATED"


def test_unknown_wp5_mode_is_refused(tmp_path):
    with pytest.raises(ValueError, match="wp5 must be one of"):
        s11.run_world(None, tmp_path / "x", design="reference", wp5="frozen")


def test_wp5_records_default_off_leaves_the_tree_without_them(tmp_path):
    """``write_world_tree`` without ``wp5_records``: no release copy, no capacity workload, no receipt sidecar (the
    default-mode tree is unchanged); with it, all three, bound as wp5-contract reads them."""
    world = wv.make_reference_worlds(moment_sample=20_000)["W3"]
    plain = vt.write_world_tree(tmp_path / "a", world, config=vt.WORLD_CONFIGS["dev"], sizes={"*": 5})
    assert not (plain.campaign_dir / vt.RELEASE_COPY).exists()
    assert not list(plain.campaign_dir.rglob("capacity-workload-*.json"))
    assert not list(plain.campaign_dir.rglob(vt.ADMISSION_RECEIPT))
    rec = vt.write_world_tree(tmp_path / "b", world, config=vt.WORLD_CONFIGS["dev"], sizes={"*": 5}, wp5_records=True)
    assert pv4.release_json_sha256_of_campaign(rec.campaign_dir)
    assert pv4.capacity_workload_sha256_of_campaign(rec.campaign_dir)
    runs = sorted(p.name for p in (rec.campaign_dir / "raw").iterdir())
    with __import__("analysis.preregistered.campaign_rows", fromlist=["x"]).allow_rehearsal_data():
        assert pv4.admission_receipt_schema_of_runs(runs, [rec.campaign_dir]) == "paper1-vllm-admission-receipt-v2"
    trace = next((rec.campaign_dir / "raw").rglob("admission-trace.jsonl")).read_text().splitlines()
    assert all("waiting_ids" in json.loads(x) for x in trace)
    assert all("waiting_ids" not in json.loads(x)
               for x in next((plain.campaign_dir / "raw").rglob("admission-trace.jsonl")).read_text().splitlines())
