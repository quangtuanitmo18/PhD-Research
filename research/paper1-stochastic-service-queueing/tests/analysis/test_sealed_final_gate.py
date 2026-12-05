"""Sealed FINAL analysis gate (sample-size record 2026-12-04 §6A.2-6A.3, §6A.5, §6D.2 a).

Synthetic fixtures only; no FINAL inventory is printed or tabulated.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.adapter.common import load_scenario_freeze
from analysis.main import service_model as sm
from analysis.preregistered import campaign_rows as cr
from analysis.preregistered import sealed_final as sf
from tests.analysis.campaign_fixture import (
    RunSpec,
    build_campaign,
    write_export_inventory,
    write_receipt,
    write_scenario_freeze,
)
from tests.analysis.t8_fixtures import make_t8_freeze_fixture

CID = "nvidia-campaign-v4-final"
E3 = f"{CID}-main7b-E3-seed11"
E5 = f"{CID}-external3b-E5-seed11"
NOW = "2027-01-01T00:00:00+00:00"


def _att(n, *, pid):
    return [(f"{pid}{i}", "F1", 256, 128, 10 + i, "stop", 100.0 + i) for i in range(n)]


def _binding(written) -> cr.FrozenBinding:
    return cr.FrozenBinding(Path(written["manifest_path"]), Path(written["receipt_path"]),
                            str(written["receipt_sha256"]))


@pytest.fixture(scope="module")
def v4_final(tmp_path_factory):
    root = tmp_path_factory.mktemp("v4-final")
    runs = [
        RunSpec(E3, "P03", "FINAL", 11, "NATURAL_EOS", _att(2, pid="f"), stage="E3", model_id="main7b"),
        RunSpec(E5, "P03", "FINAL", 11, "NATURAL_EOS", _att(2, pid="g"), stage="E5", model_id="external3b"),
    ]
    campaign, assets = build_campaign(root, runs, campaign_id=CID)
    write_scenario_freeze(campaign, {}, grid_ms=(1000.0, 2000.0, 2500.0, 5000.0))
    inv_path = write_export_inventory(campaign, CID)
    receipt = write_receipt(root / "copy-receipt.json", campaign, CID,
                            export_inventory_sha256=hashlib.sha256(inv_path.read_bytes()).hexdigest(),
                            archive_sha256="a" * 64)
    digest = sf.sealed_final_inventory_sha256(json.loads(inv_path.read_text()))
    manifest, _ = make_t8_freeze_fixture(families=("lognormal",), deadlines_s=(1.0, 2.0, 2.5, 5.0))
    m7 = sm.write_frozen_model_bundle(manifest, root / "frozen-main7b", sealed_final_inventory_sha256=digest)
    # a distinct manifest for 3B (Task 6 review), so the two receipts differ
    manifest3, _ = make_t8_freeze_fixture(families=("gamma",), deadlines_s=(1.0, 2.0, 2.5, 5.0))
    m3 = sm.write_frozen_model_bundle(manifest3, root / "frozen-external3b", sealed_final_inventory_sha256=digest)
    assert m3["receipt_sha256"] != m7["receipt_sha256"]
    assert m3["manifest_sha256"] != m7["manifest_sha256"]
    return SimpleNamespace(root=root, campaign=campaign, assets=assets, receipt=receipt,
                           freeze=load_scenario_freeze(campaign), manifest=manifest, digest=digest,
                           m7=_binding(m7), m3=_binding(m3), run_ids=[E3, E5])


def _copy_campaign(v4_final, tmp_path) -> Path:
    """A per-test copy, so each test has its own fixed opening log next to its campaign."""
    dst = tmp_path / "campaign"
    shutil.copytree(v4_final.campaign, dst)
    return dst


@pytest.fixture
def camp(v4_final, tmp_path):
    return _copy_campaign(v4_final, tmp_path)


def _log(campaign) -> Path:
    return sf.opening_log_path(campaign, CID)


def _kw(v4_final, campaign, **over):
    kw = {"copy_receipt": v4_final.receipt, "freeze": v4_final.freeze, "main7b": v4_final.m7,
          "external3b": v4_final.m3, "opening_log": _log(campaign), "now": lambda: NOW}
    kw.update(over)
    return kw


def test_sealed_gate_opens_once_and_binds_both_receipts(v4_final, camp):
    log = _log(camp)
    kw = _kw(v4_final, camp)
    gate = cr.open_sealed_final_gate(camp, **kw)
    assert gate.sealed.sealed_final_inventory_sha256 == v4_final.digest
    assert gate.sealed.external3b_receipt_sha256 == v4_final.m3.expected_receipt_sha256
    assert [json.loads(x)["event"] for x in log.read_text().splitlines()] == ["OPENED"]
    with pytest.raises(sf.FinalAlreadyOpenedError, match="reason"):
        cr.open_sealed_final_gate(camp, **kw)
    cr.open_sealed_final_gate(camp, **kw, reopen_reason="adapter rerun after a disk-full error")
    assert [json.loads(x)["event"] for x in log.read_text().splitlines()] == ["OPENED", "REOPENED"]
    with pytest.raises(sf.FinalAlreadyOpenedError, match="binding"):
        cr.open_sealed_final_gate(camp, **{**kw, "external3b": None},
                                  external3b_not_frozen=True, reopen_reason="x")
    rows = cr.load_rows(camp, v4_final.assets, splits=["FINAL"], final_gate=gate)
    assert rows.used_runs == sorted(v4_final.run_ids) and rows.not_opened == []


def test_opening_log_line_fields(v4_final, camp):
    log = _log(camp)
    gate = cr.open_sealed_final_gate(camp, **_kw(v4_final, camp))
    (line,) = [json.loads(x) for x in log.read_text().splitlines()]
    assert line["event"] == "OPENED" and line["time_utc"] == NOW and line["reason"] is None
    assert line["external3b_status"] == "BOUND"
    assert line["campaign_id"] == CID and line["archive_sha256"] == "a" * 64
    ledger_sha = hashlib.sha256((v4_final.campaign / "manifest" / "campaign-ledger.json").read_bytes()).hexdigest()
    assert line["source_ledger_sha256"] == ledger_sha == gate.sealed.source_ledger_sha256
    assert line["main7b_receipt_sha256"] == v4_final.m7.expected_receipt_sha256
    assert line["main7b_manifest_sha256"] == gate.manifest_sha256 == gate.sealed.main7b_manifest_sha256
    assert gate.receipt_sha256 == v4_final.m7.expected_receipt_sha256
    # I1: the gate carries the event, time and the sha256 of the exact line it wrote
    assert (gate.opening_event, gate.opening_time_utc) == ("OPENED", NOW)
    assert gate.opening_line_sha256 == hashlib.sha256(log.read_bytes()).hexdigest()


def test_second_opening_via_another_log_path_refused(v4_final, camp, tmp_path):
    cr.open_sealed_final_gate(camp, **_kw(v4_final, camp))
    other = tmp_path / "another-opening-log.jsonl"
    for path in (other, camp / f"{CID}.final-opening-log.jsonl"):
        with pytest.raises(ValueError, match="opening log must be"):
            cr.open_sealed_final_gate(camp, **_kw(v4_final, camp, opening_log=path), reopen_reason="x")
        assert not path.exists()
    assert [json.loads(x)["event"] for x in _log(camp).read_text().splitlines()] == ["OPENED"]


def _case_v1_receipt(v, tmp, campaign):
    w = sm.write_frozen_model_bundle(v.manifest, tmp / "v1")
    return {"main7b": _binding(w)}, "6D.2 a"


def _case_zero_digest(v, tmp, campaign):
    w = sm.write_frozen_model_bundle(v.manifest, tmp / "v2zero", sealed_final_inventory_sha256="0" * 64)
    return {"main7b": _binding(w)}, "6D.2 a"


def _case_o2(v, tmp, campaign):
    manifest, _ = make_t8_freeze_fixture(families=("lognormal",), deadlines_s=(0.5, 1.0, 2.0))
    w = sm.write_frozen_model_bundle(manifest, tmp / "o2", sealed_final_inventory_sha256=v.digest)
    return {"main7b": _binding(w)}, "O2"


def _case_tampered(v, tmp, campaign):
    path = campaign / "sealed-final" / E3 / "bundle.json"
    path.write_bytes(path.read_bytes() + b" ")
    return {}, "differs from the inventory"


def _case_extra_file(v, tmp, campaign):
    (campaign / "sealed-final" / E3 / "extra.json").write_text("{}")
    return {}, "not in the inventory"


def _case_receipt_inventory(v, tmp, campaign):
    receipt = write_receipt(tmp / "receipt.json", campaign, CID, export_inventory_sha256="b" * 64,
                            archive_sha256="a" * 64)
    return {"copy_receipt": receipt}, "export_inventory_sha256"


def _case_no_3b_declaration(v, tmp, campaign):
    return {"external3b": None}, "3B"


def _case_7b_bundle_as_3b(v, tmp, campaign):
    # the 7B manifest written again to another directory: other paths, same manifest and receipt SHA-256
    w = sm.write_frozen_model_bundle(v.manifest, tmp / "7b-as-3b", sealed_final_inventory_sha256=v.digest)
    return {"external3b": _binding(w)}, "7B/3B"


def _case_same_receipt_for_both(v, tmp, campaign):
    return {"external3b": v.m7}, "7B/3B"


def _case_foreign_log_path(v, tmp, campaign):
    return {"opening_log": tmp / "opening.jsonl"}, "opening log must be"


@pytest.mark.parametrize("case", [_case_v1_receipt, _case_zero_digest, _case_o2, _case_tampered,
                                  _case_extra_file, _case_receipt_inventory, _case_no_3b_declaration,
                                  _case_7b_bundle_as_3b, _case_same_receipt_for_both, _case_foreign_log_path],
                         ids=lambda f: f.__name__[len("_case_"):])
def test_refused_openings_write_no_log_line(v4_final, camp, tmp_path, case):
    over, match = case(v4_final, tmp_path, camp)
    with pytest.raises(ValueError, match=match):
        cr.open_sealed_final_gate(camp, **_kw(v4_final, camp, **over))
    assert not _log(camp).exists()
    assert not (tmp_path / "opening.jsonl").exists()


def test_v4_final_refused_through_the_v3_gate(v4_final, monkeypatch):
    gate = cr.open_final_gate(v4_final.m7.manifest_path, v4_final.m7.receipt_path,
                              expected_receipt_sha256=v4_final.m7.expected_receipt_sha256)
    opened = []
    real = cr._read_json
    monkeypatch.setattr(cr, "_read_json", lambda p: (opened.append(str(p)), real(p))[1])
    with pytest.raises(cr.ForbiddenSplitError, match="sealed-final gate"):
        cr.load_rows(v4_final.campaign, v4_final.assets, splits=["FINAL"], final_gate=gate)
    assert not any("sealed-final" in p for p in opened)


def test_e5_not_opened_without_3b(v4_final, camp, monkeypatch):
    log = _log(camp)
    gate = cr.open_sealed_final_gate(camp, **_kw(v4_final, camp, external3b=None), external3b_not_frozen=True)
    assert gate.sealed.external3b_receipt_sha256 is None
    assert json.loads(log.read_text().splitlines()[0])["external3b_status"] == "NOT_FROZEN"
    opened = []
    real = cr._read_json
    monkeypatch.setattr(cr, "_read_json", lambda p: (opened.append(str(p)), real(p))[1])
    rows = cr.load_rows(camp, v4_final.assets, splits=["FINAL"], final_gate=gate)
    assert rows.used_runs == [E3]
    assert rows.not_opened == [
        {"run_id": E5, "reason": "E5 not opened: no verified 3B model freeze (sample-size record §6A.5)"}
    ]
    assert not any(E5 in p and p.endswith("bundle.json") for p in opened)
    assert {r.run_id for r in rows.rows} == {E3}


def test_sealed_gate_for_another_campaign_refused(v4_final, camp, tmp_path):
    gate = cr.open_sealed_final_gate(camp, **_kw(v4_final, camp))
    other = tmp_path / "other"
    shutil.copytree(v4_final.campaign, other)
    ledger_path = other / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["campaign_id"] = "nvidia-campaign-v4-other"
    ledger_path.write_text(json.dumps(ledger))
    with pytest.raises(cr.ForbiddenSplitError, match="sealed-final gate"):
        cr.load_rows(ledger_path.parent.parent, v4_final.assets, splits=["FINAL"], final_gate=gate)


def test_external3b_with_not_frozen_declaration_refused(v4_final, camp):
    with pytest.raises(ValueError, match="3B"):
        cr.open_sealed_final_gate(camp, **_kw(v4_final, camp), external3b_not_frozen=True)
    assert not _log(camp).exists()


def test_load_rows_refuses_a_ledger_other_than_the_verified_one(v4_final, camp, monkeypatch):
    gate = cr.open_sealed_final_gate(camp, **_kw(v4_final, camp))
    campaign = camp
    ledger_path = campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["note"] = "edited after the opening"  # same campaign_id, different bytes
    ledger_path.write_text(json.dumps(ledger))
    opened = []
    real = cr._read_json
    monkeypatch.setattr(cr, "_read_json", lambda p: (opened.append(str(p)), real(p))[1])
    with pytest.raises(cr.ForbiddenSplitError, match="ledger differs"):
        cr.load_rows(campaign, v4_final.assets, splits=["FINAL"], final_gate=gate)
    assert not any("sealed-final" in p for p in opened)


@pytest.mark.parametrize(("model_id", "ok"), [("external3b", True), ("main7b", False)])
def test_3b_deadline_source_must_name_external3b(model_id, ok):
    policy = {"deadlines_s": [1.0], "deadline_source": {"model_id": model_id, "deadline_grid_ms": [1000.0]}}
    manifest = SimpleNamespace(freeze_context=SimpleNamespace(evaluation_policy=policy))
    if ok:
        cr._check_deadline_source_model(manifest, "external3b", "external3b (3B)")
    else:
        with pytest.raises(ValueError, match="3B"):
            cr._check_deadline_source_model(manifest, "external3b", "external3b (3B)")
