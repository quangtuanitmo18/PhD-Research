"""``pipeline_v4 wp5-contract`` and the freeze cross-check (reviewer ruling 2026-12-09 WP5 contract writer).

Category A: implements the signed WP5 record (docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md), decision
table row "G1–G7 all pass": fill F2–F5, F11, F15, F16; compute F17; re-sign with the values and the code commit.
Rules: (1) every value read from the decision report, the DEV fit, the DEV campaign and the re-sign record, with
named refusals; (2) ``freeze`` compares release_json_sha256 and capacity_workload_sha256 with the DEV campaign's
records; (3) the re-sign template's rows and sign-off format are the ones the code checks; (5) the S11 contract is
labelled synthetic. Fixture DEV tree (``v4_dev_tree_fixture`` + ``v4_wp5_contract_fixture``); no FINAL data is read.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import wp5_contract as wc
from tests.analysis import v4_wp5_contract_fixture as fx
from tests.analysis.test_pipeline_v4_cli import FINAL_CONFIG, SEALED, _final_hashes_file
from tests.analysis.test_pipeline_v4_g5 import _add_selection_schedules
from tests.analysis.v4_dev_tree_fixture import build_dev_tree

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "docs" / "plans" / "2026-12-09-paper1-wp5-resign-template-plan.md"
SHEET = REPO / "docs" / "plans" / "2026-12-09-paper1-main-rental-operator-sections-plan.md"


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def w(tmp_path_factory):
    """A DEV tree with the three DEV records, its DEV fit (eligible kernel) and an ELIGIBLE decision report."""
    root = tmp_path_factory.mktemp("wp5c")
    tree = build_dev_tree(root / "tree")
    _add_selection_schedules(tree)
    recorded = fx.add_wp5_dev_records(tree.campaign)
    assert pv4.main(["fit-dev", "--campaign-dir", str(tree.campaign), "--asset-root", str(tree.assets),
                     "--config", str(tree.config), "--model-id", "main7b", "--out", str(root / "fit")]) == 0
    fit_sha = json.loads((root / "fit" / pv4.CLI_RUN_FILE).read_text())["dev_fit_sha256"]
    fit = pv4.load_dev_fit(root / "fit" / pv4.DEV_FIT_FILE, expected_sha256=fit_sha)
    assert fit.selection_report is not None
    ledger = _sha(tree.campaign / "manifest" / "campaign-ledger.json")
    report = fx.decision_report(fit, fit_sha, ledger)
    rep_sha = fx.write_json(root / "wp5-decision.json", report)
    return SimpleNamespace(root=root, tree=tree, fit=fit, fit_sha=fit_sha, ledger=ledger, recorded=recorded,
                           report=report, report_path=root / "wp5-decision.json", report_sha=rep_sha)


def _argv(w, out: Path, *, report: Path | None = None, report_sha: str | None = None, record: Path | None = None,
          dry: bool = False, campaign: Path | None = None) -> list:
    argv = ["wp5-contract", "--campaign-dir", campaign or w.tree.campaign, "--wp5-decision", report or w.report_path,
            "--wp5-decision-sha256", report_sha or w.report_sha, "--dev-fit", w.root / "fit" / pv4.DEV_FIT_FILE,
            "--dev-fit-sha256", w.fit_sha, "--out", out]
    if record is not None:
        argv += ["--resign-record", record]
    return [*argv, "--dry-run"] if dry else argv


def _run(argv: list, capsys) -> tuple[int, str, str]:
    code = pv4.main([str(a) for a in argv])
    cap = capsys.readouterr()
    return code, cap.out, cap.err


def _dry_rows(w, capsys, tmp_path) -> list[str]:
    code, out, err = _run(_argv(w, tmp_path / "dry", dry=True), capsys)
    assert code == 0, err
    assert not (tmp_path / "dry").exists()  # the dry run writes nothing
    return [ln for ln in out.splitlines() if ln.startswith("| ")]


def _report(w, tmp_path: Path, **over) -> tuple[Path, str]:
    path = tmp_path / "decision.json"
    return path, fx.write_json(path, fx.decision_report(w.fit, w.fit_sha, w.ledger, **over))


# --- the dry run: every value from its source -----------------------------------------------------------------------

def test_dry_run_prints_every_value_from_its_source(w, capsys, tmp_path):
    rows = _dry_rows(w, capsys, tmp_path)
    keys = [re.search(r"`([^`]+)`", r).group(1) for r in rows]
    assert keys == [k for _f, k in pv4.WP5_RESIGN_ROWS]
    vals = wc.resign_value_rows("\n".join(rows), [k for k in keys if k != "code_commit"])
    prov = w.fit.provenance
    assert vals["K"] == 16 and vals["k_origin"] == "CONFIGURED"  # F2, F16 <- G2
    assert vals["max_supported_c_adm"] == 12  # F3 <- G3 support on the winning kernel's rows
    assert vals["max_supported_q_adm"] is None and vals["state_subset"] == ["c_adm"]  # F4, F5
    assert vals["initial_condition"] == "FINITE_WINDOW_EMPTY_START"  # F11
    assert vals["k_sensitivity"] == [8, 12, 16]  # F16, signed 2026-11-11
    for k in ("train_split_sha256", "selection_split_sha256", "selection_run_ids", "fitted_model_sha256"):
        assert vals[f"calibration_provenance.{k}"] == prov[k]  # F15 <- DEV fit
    assert vals["calibration_provenance.release_json_sha256"] == w.recorded["release_json_sha256"]
    assert vals["calibration_provenance.capacity_workload_sha256"] == w.recorded["capacity_workload_sha256"]
    assert vals["calibration_provenance.admission_receipt_schema"] == fx.RECEIPT_SCHEMA
    assert vals["analysis_code_hash"] == pv4.analysis_code_hash()
    assert all(vals[f"outcome.G{i}"] == "PASS" for i in range(1, 8))
    assert wc.RESIGN_NOT_IN_RECORD_TEXT in "\n".join(rows)


# --- the happy path, then freeze compares -------------------------------------------------------------------------

@pytest.fixture(scope="module")
def written(w, tmp_path_factory):
    import contextlib
    import io

    tmp = tmp_path_factory.mktemp("wp5c-write")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert pv4.main([str(a) for a in _argv(w, tmp / "dry", dry=True)]) == 0
    rows = [ln for ln in buf.getvalue().splitlines() if ln.startswith("| ")]
    record = tmp / "2026-12-20-paper1-wp5-resign-values.md"
    record.write_text(fx.resign_record(rows), encoding="utf-8")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = pv4.main([str(a) for a in _argv(w, tmp / "contract", record=record)])
    return SimpleNamespace(tmp=tmp, code=code, record=record, out=out.getvalue(),
                           path=tmp / "contract" / pv4.WP5_CONTRACT_FILE)


def test_signed_record_writes_a_valid_contract_once(w, written, capsys):
    assert written.code == 0
    contract = json.loads(written.path.read_text())
    wc.validate_frozen_wp5_contract(contract, kernel_uses_q_adm=False)
    assert contract["calibration_provenance"]["decision_record_sha256"] == _sha(written.record)
    assert contract["contract_sha256"] == wc.compute_contract_sha256(contract)
    assert wc.REHEARSAL_KEY not in contract and wc.SYNTHETIC_KEY not in contract
    summary = json.loads(written.out.strip().splitlines()[-1])
    assert set(summary) == {"wp5_contract", "wp5_contract_file_sha256", "contract_sha256", "decision_record_sha256"}
    assert summary["wp5_contract_file_sha256"] == _sha(written.path)
    run = json.loads((written.path.parent / pv4.CLI_RUN_FILE).read_text())
    assert run["resign_signoff"]["signer"] == wc.RESIGN_SIGNER and run["resign_signoff"]["code_commit"] == fx.COMMIT
    code, _out, err = _run(_argv(w, written.path.parent, record=written.record), capsys)  # write once
    assert code == 2 and "refusing to overwrite" in err


def _freeze_argv(w, contract: Path, out: Path) -> list:
    return ["freeze", "--dev-fit", w.root / "fit" / pv4.DEV_FIT_FILE, "--dev-fit-sha256", w.fit_sha,
            "--wp5-contract", contract, "--campaign-dir", w.tree.campaign, "--asset-root", w.tree.assets,
            "--config", w.tree.config, "--final-config", FINAL_CONFIG,
            "--final-schedule-hashes", _final_hashes_file(out.parent / f"{out.name}-hashes.json"),
            "--sealed-final-inventory-sha256", SEALED, "--out", out]


def test_freeze_takes_the_written_contract_and_records_the_match(w, written, capsys, tmp_path):
    code, _out, err = _run(_freeze_argv(w, written.path, tmp_path / "freeze"), capsys)
    assert code == 0, err
    check = json.loads((tmp_path / "freeze" / pv4.CLI_RUN_FILE).read_text())["wp5_contract_dev_check"]
    assert check == {"status": "MATCH", **w.recorded}


@pytest.mark.parametrize(("key", "code_name"), [("release_json_sha256", "WP5_CONTRACT_RELEASE_MISMATCH"),
                                                ("capacity_workload_sha256", "WP5_CONTRACT_CAPACITY_WORKLOAD_MISMATCH")])
def test_freeze_refuses_a_contract_whose_dev_records_differ(w, written, capsys, tmp_path, key, code_name):
    contract = json.loads(written.path.read_text())
    contract["calibration_provenance"][key] = "f" * 64
    contract["contract_sha256"] = wc.compute_contract_sha256(contract)
    (tmp_path / "c.json").write_text(json.dumps(contract))
    code, _out, err = _run(_freeze_argv(w, tmp_path / "c.json", tmp_path / "freeze"), capsys)
    assert code == 2 and code_name in err and not (tmp_path / "freeze").exists()


@pytest.mark.parametrize("label", [wc.SYNTHETIC_KEY, wc.REHEARSAL_KEY])
def test_freeze_refuses_a_labelled_contract_without_rehearsal(w, written, capsys, tmp_path, label):
    contract = {**json.loads(written.path.read_text()), label: True}
    contract["contract_sha256"] = wc.compute_contract_sha256(contract)
    (tmp_path / "c.json").write_text(json.dumps(contract))
    code, _out, err = _run(_freeze_argv(w, tmp_path / "c.json", tmp_path / "freeze"), capsys)
    assert code == 2 and "WP5_CONTRACT_NOT_PRODUCTION" in err


def test_dev_check_does_not_compare_a_synthetic_contract_in_a_rehearsal(w):
    synthetic = {"status": "FROZEN_WP5", wc.SYNTHETIC_KEY: True, "calibration_provenance": {}}
    assert pv4.wp5_contract_dev_check(synthetic, w.tree.campaign, rehearsal=True)["status"] == "NOT_COMPARED_SYNTHETIC"
    unsupported = {"status": "UNSUPPORTED", "reason": "x"}
    assert pv4.wp5_contract_dev_check(unsupported, w.tree.campaign, rehearsal=False)["status"] == "NOT_APPLICABLE"


# --- refusals of wp5-contract ---------------------------------------------------------------------------------------

def test_refuses_when_the_decision_is_not_eligible(w, capsys, tmp_path):
    path, sha = _report(w, tmp_path, decision={"decision": "INCOMPLETE"})
    code, _o, err = _run(_argv(w, tmp_path / "o", report=path, report_sha=sha, dry=True), capsys)
    assert code == 2 and "WP5_DECISION_NOT_ELIGIBLE" in err


def test_refuses_a_decision_report_of_another_fit_or_sha(w, capsys, tmp_path):
    path, sha = _report(w, tmp_path, eligible_kernel={"eligible": True, "winning_family": "x", "dev_fit_sha256": "0"})
    code, _o, err = _run(_argv(w, tmp_path / "o", report=path, report_sha=sha, dry=True), capsys)
    assert code == 2 and "WP5_DECISION_NOT_BOUND" in err
    code, _o, err = _run(_argv(w, tmp_path / "o", report=path, report_sha="0" * 64, dry=True), capsys)
    assert code == 2 and "WP5_DECISION_NOT_BOUND" in err


def test_refuses_provisional_g3_support(w, capsys, tmp_path):
    path, sha = _report(w, tmp_path, support={"support_basis": "ALL_MIX1_TRAIN_ROWS_PROVISIONAL", "provisional": True})
    code, _o, err = _run(_argv(w, tmp_path / "o", report=path, report_sha=sha, dry=True), capsys)
    assert code == 2 and "WP5_SUPPORT_PROVISIONAL" in err


def test_refuses_a_missing_value(w, capsys, tmp_path):
    path, sha = _report(w, tmp_path, g2={"K": None})
    code, _o, err = _run(_argv(w, tmp_path / "o", report=path, report_sha=sha, dry=True), capsys)
    assert code == 2 and "WP5_VALUE_MISSING" in err and "'K'" in err


def test_refuses_without_a_signed_record(w, capsys, tmp_path):
    rows = _dry_rows(w, capsys, tmp_path)
    code, _o, err = _run(_argv(w, tmp_path / "o"), capsys)
    assert code == 2 and "WP5_RESIGN_NOT_SIGNED" in err
    (tmp_path / "r.md").write_text(fx.resign_record(rows, signoff=fx.EMPTY_SIGNOFF))
    code, _o, err = _run(_argv(w, tmp_path / "o", record=tmp_path / "r.md"), capsys)
    assert code == 2 and "WP5_RESIGN_NOT_SIGNED" in err and not (tmp_path / "o").exists()
    # the stand-in rehearsal signer is no signature outside a rehearsal
    rehearsal_row = f'| Researcher | {wc.REHEARSAL_SIGNER} | 2026-12-20 | "rehearsal" |'
    (tmp_path / "r2.md").write_text(fx.resign_record(rows, signoff=rehearsal_row))
    code, _o, err = _run(_argv(w, tmp_path / "o", record=tmp_path / "r2.md"), capsys)
    assert code == 2 and "WP5_RESIGN_NOT_SIGNED" in err


def test_refuses_a_record_whose_values_differ_or_lack_the_commit(w, capsys, tmp_path):
    rows = _dry_rows(w, capsys, tmp_path)
    changed = [r.replace("| `K` | `16` |", "| `K` | `15` |") for r in rows]
    assert changed != rows
    (tmp_path / "r.md").write_text(fx.resign_record(changed))
    code, _o, err = _run(_argv(w, tmp_path / "o", record=tmp_path / "r.md"), capsys)
    assert code == 2 and "WP5_RESIGN_VALUES_DIFFER" in err and "'K'" in err
    (tmp_path / "r2.md").write_text(fx.resign_record(rows, commit=None))
    code, _o, err = _run(_argv(w, tmp_path / "o", record=tmp_path / "r2.md"), capsys)
    assert code == 2 and "WP5_RESIGN_VALUE_MISSING" in err


def test_refuses_when_the_dev_campaign_lacks_a_record(w, capsys, tmp_path):
    import shutil

    camp = tmp_path / w.tree.campaign.name
    shutil.copytree(w.tree.campaign, camp, ignore=shutil.ignore_patterns("sealed-final"))
    (camp / "manifest" / "release.json").unlink()
    code, _o, err = _run(_argv(w, tmp_path / "o", campaign=camp, dry=True), capsys)
    assert code == 2 and "WP5_RELEASE_NOT_RECORDED" in err
    (camp / "manifest" / "release.json").write_text(json.dumps(fx.FIXTURE_RELEASE))  # not preflight's canonical copy
    code, _o, err = _run(_argv(w, tmp_path / "o", campaign=camp, dry=True), capsys)
    assert code == 2 and "WP5_RELEASE_COPY_NOT_CANONICAL" in err
    (camp / "manifest" / "release.json").write_text(json.dumps(fx.FIXTURE_RELEASE, indent=2, sort_keys=True) + "\n")
    (camp / "qualification" / "capacity-workload-main7b.json").write_text("{}")
    code, _o, err = _run(_argv(w, tmp_path / "o", campaign=camp, dry=True), capsys)
    assert code == 2 and "WP5_CAPACITY_WORKLOAD_NOT_RECORDED" in err


def test_receipt_schema_is_read_from_every_fit_run(w, tmp_path):
    import shutil

    camp = tmp_path / "c"
    shutil.copytree(w.tree.campaign, camp, ignore=shutil.ignore_patterns("sealed-final"))
    runs = list(w.fit.provenance["selection_run_ids"])
    assert pv4.admission_receipt_schema_of_runs(runs, [camp]) == fx.RECEIPT_SCHEMA
    fx.add_receipt(camp, runs[0], "paper1-vllm-admission-receipt-v1")
    with pytest.raises(ValueError, match="WP5_ADMISSION_RECEIPT_SCHEMA"):
        pv4.admission_receipt_schema_of_runs(runs, [camp])
    (camp / "raw" / runs[0] / "evidence" / "admission-receipt.json").write_text("{}")
    with pytest.raises(ValueError, match="WP5_ADMISSION_RECEIPT_MISSING"):
        pv4.admission_receipt_schema_of_runs(runs, [camp])
    with pytest.raises(ValueError, match="WP5_ADMISSION_RECEIPT_MISSING"):
        pv4.admission_receipt_schema_of_runs(["not-a-run"], [camp])


# --- constants and documents ----------------------------------------------------------------------------------------

def test_constants_mirror_the_pod_side_names():
    from paper1 import nvidia_commands as cmds
    from paper1.vllm_admission import RECEIPT_SCHEMA_VERSION

    assert pv4.CAPACITY_WORKLOAD_KEY == cmds.CAPACITY_WORKLOAD_INVENTORY_KEY
    assert fx.RECEIPT_SCHEMA == RECEIPT_SCHEMA_VERSION
    assert wc.K_SENSITIVITY == (8, 12, 16)


def test_the_template_lists_every_row_blank_and_its_signoff_row_refuses():
    text = TEMPLATE.read_text(encoding="utf-8")
    rows = [ln for ln in text.splitlines() if re.match(r"^\| (F\d+|G\d|code) \| `", ln)]
    assert [(r.split("|")[1].strip(), re.search(r"`([^`]+)`", r).group(1)) for r in rows] == list(pv4.WP5_RESIGN_ROWS)
    for r in rows:
        cell = r.split("|")[3].strip()
        assert cell in ("", wc.RESIGN_NOT_IN_RECORD_TEXT), r  # every DEV value blank
    with pytest.raises(ValueError, match="WP5_RESIGN_NOT_SIGNED"):
        wc.resign_signoff(text)
    with pytest.raises(ValueError, match="WP5_RESIGN_VALUE_MISSING"):
        wc.resign_value_rows(text, [k for _f, k in pv4.WP5_RESIGN_ROWS])
    assert f"| {wc.RESIGN_ROLE} | | | |" in text
    for needed in ("docs/decisions/<date>-paper1-wp5-resign-values.md", "wp5-contract", "--dry-run", wc.RESIGN_SIGNER):
        assert needed in text


def test_signoff_check_accepts_the_signed_form_only():
    assert wc.resign_signoff(fx.SIGNOFF)["date"] == "2026-12-20"
    assert wc.resign_signoff('| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-20 | ký “Đã ký” |')
    for bad in (fx.EMPTY_SIGNOFF,
                "| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-20 | signed |",  # no quoted words
                '| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | "ok" |',  # no date
                '| Researcher | Thanh | 2026-12-20 | "ok" |'):  # another name string
        with pytest.raises(ValueError, match="WP5_RESIGN_NOT_SIGNED"):
            wc.resign_signoff(bad)
    stand_in = f'| Researcher | {wc.REHEARSAL_SIGNER} | 2026-12-20 | "rehearsal" |'
    assert wc.resign_signoff(stand_in, rehearsal=True)["signer"] == wc.REHEARSAL_SIGNER


def test_the_operator_sheet_runs_the_dry_run_and_the_writer_before_the_freeze():
    lines = [ln for ln in SHEET.read_text(encoding="utf-8").splitlines()
             if ln.startswith("python -m analysis.main.pipeline_v4 ")]
    cmds = [ln.split()[3] for ln in lines]
    dry = next(i for i, ln in enumerate(lines) if " wp5-contract " in ln and "--dry-run" in ln)
    write = next(i for i, ln in enumerate(lines) if " wp5-contract " in ln and "--resign-record" in ln)
    freeze = next(i for i, c in enumerate(cmds) if c == "freeze")
    assert dry < write < freeze
    assert '--out "${MR_RESULTS}/wp5-contract"' in lines[write]
    assert '--wp5-contract "${MR_WP5_CONTRACT}"' in lines[freeze]
    assert "MR_WP5_CONTRACT" in SHEET.read_text(encoding="utf-8").split(lines[freeze])[0]
