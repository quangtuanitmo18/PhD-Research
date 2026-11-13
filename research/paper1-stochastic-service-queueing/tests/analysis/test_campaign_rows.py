from __future__ import annotations

import json

import pytest

from analysis.preregistered import campaign_rows as cr
from tests.analysis.campaign_fixture import (
    RunSpec,
    build_campaign,
    rehash_assets,
    rehash_bundle,
    write_receipt,
)


def _att(n, *, pid="p", fam="F1", l_bin=256, out_max=128, s=100.0):
    return [(f"{pid}{i}", fam, l_bin, out_max, 10 + i, "stop", s + i) for i in range(n)]


def _runs():
    return [
        RunSpec("r-train", "P03", "TRAIN", 11, "NATURAL_EOS", _att(3)),
        RunSpec("r-sel", "P03", "SELECTION", 47, "NATURAL_EOS", _att(2, pid="s")),
        RunSpec("r-final", "P03", "FINAL", 11, "NATURAL_EOS", _att(2, pid="f")),
        RunSpec("r-partial", "P03", "TRAIN", 29, "NATURAL_EOS", _att(1), status="PARTIAL"),
        RunSpec("r-noraw", "P03", "TRAIN", 61, "NATURAL_EOS", _att(1), raw_status="RAW_CAPTURE_MISSING"),
    ]


def test_train_rows_joined_and_excluded_reported(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs())
    out = cr.load_rows(campaign, assets, splits=["TRAIN"])
    assert out.used_runs == ["r-train"]
    assert [r.attempt_index for r in out.rows] == [0, 1, 2]
    assert out.rows[1].prompt_id == "p1" and out.rows[1].s_ms == 101.0
    assert out.rows[0].output_tokens_actual == 10 and out.rows[0].family == "F1"
    reasons = {e["run_id"]: e["reason"] for e in out.excluded}
    assert reasons == {"r-partial": "ledger status PARTIAL", "r-noraw": "raw evidence RAW_CAPTURE_MISSING"}


def test_final_cannot_be_requested(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs())
    with pytest.raises(cr.ForbiddenSplitError):
        cr.load_rows(campaign, assets, splits=["TRAIN", "FINAL"])


def test_sealed_final_is_never_opened(tmp_path, monkeypatch):
    campaign, assets = build_campaign(tmp_path, _runs())
    opened = []
    real = cr._read_json

    def spy(path):
        opened.append(str(path))
        return real(path)

    monkeypatch.setattr(cr, "_read_json", spy)
    cr.load_rows(campaign, assets, splits=["TRAIN", "SELECTION"])
    assert not any("sealed-final" in p for p in opened)


def test_split_disagreement_refused(tmp_path):
    runs = _runs()[:1]
    campaign, assets = build_campaign(tmp_path, runs)
    inv = assets / "workloads" / "measurement-closed-inventory.jsonl"
    inv.write_text(inv.read_text().replace('"TRAIN"', '"SELECTION"'))
    rehash_assets(assets)
    with pytest.raises(ValueError, match="inventory split"):
        cr.load_rows(campaign, assets, splits=["TRAIN"])


def test_ledger_select_alias(tmp_path):
    campaign, assets = build_campaign(tmp_path, [RunSpec("r", "P03", "SELECTION", 47, "NATURAL_EOS", _att(1))])
    led = campaign / "manifest" / "campaign-ledger.json"
    led.write_text(led.read_text().replace('"SELECTION"', '"SELECT"'))
    bundle = campaign / "raw" / "r" / "bundle.json"
    bundle.write_text(bundle.read_text().replace('"SELECTION"', '"SELECT"'))
    rehash_bundle(campaign, "r")
    out = cr.load_rows(campaign, assets, splits=["SELECTION"])
    assert out.used_runs == ["r"] and out.rows[0].split == "SELECTION"


def test_run_filter(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs())
    out = cr.load_rows(campaign, assets, splits=["TRAIN"], run_filter=lambda e: e["replicate_seed"] == 99)
    assert out.rows == [] and out.used_runs == []


def test_inventory_hash_must_match_asset_manifest(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs()[:1])
    inv = assets / "workloads" / "measurement-closed-inventory.jsonl"
    inv.write_text(inv.read_text().replace('"p1"', '"p9"'))
    with pytest.raises(ValueError, match="asset manifest"):
        cr.load_rows(campaign, assets, splits=["TRAIN"])


def test_output_max_and_bundle_identity_checked(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs()[:1])
    inv = assets / "workloads" / "measurement-closed-inventory.jsonl"
    inv.write_text(inv.read_text().replace('"output_tokens_max": 128', '"output_tokens_max": 64'))
    rehash_assets(assets)
    with pytest.raises(ValueError, match="output_tokens_max"):
        cr.load_rows(campaign, assets, splits=["TRAIN"])
    campaign2, assets2 = build_campaign(tmp_path / "b", _runs()[:1])
    bundle = campaign2 / "raw" / "r-train" / "bundle.json"
    body = json.loads(bundle.read_text())
    body["replicate_seed"] = 29
    bundle.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="does not match the ledger"):
        cr.load_rows(campaign2, assets2, splits=["TRAIN"])
    rehash_bundle(campaign2, "r-train")
    with pytest.raises(ValueError, match="seed/stage"):
        cr.load_rows(campaign2, assets2, splits=["TRAIN"])


def test_lengths_can_be_left_unparsed(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs())
    out = cr.load_rows(campaign, assets, splits=["TRAIN"], include_lengths=False)
    assert out.rows and all(r.output_tokens_actual is None and r.s_ms is None for r in out.rows)
    assert out.skipped_other_splits == 2  # SELECTION and FINAL runs, never opened


def test_receipt_binding(tmp_path):
    campaign, _assets = build_campaign(tmp_path, _runs()[:1])
    ok = write_receipt(tmp_path / "ok.json", campaign, "c-pilot")
    assert cr.check_receipt(ok, campaign, "c-pilot")
    with pytest.raises(ValueError, match="campaign_id"):
        cr.check_receipt(ok, campaign, "c-dev")
    bad = write_receipt(tmp_path / "bad.json", campaign, "c-pilot", state="COPYING")
    with pytest.raises(ValueError, match="state"):
        cr.check_receipt(bad, campaign, "c-pilot")
    other, _ = build_campaign(tmp_path / "o", _runs()[1:2])
    foreign = write_receipt(tmp_path / "f.json", other, "c-pilot")
    with pytest.raises(ValueError, match="source_ledger_sha256"):
        cr.check_receipt(foreign, campaign, "c-pilot")


def test_completed_run_without_ledger_hash_refused(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs()[:1])
    led = campaign / "manifest" / "campaign-ledger.json"
    body = json.loads(led.read_text())
    body["runs"]["r-train"]["bundle_sha256"] = None
    led.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="without a ledger bundle_sha256"):
        cr.load_rows(campaign, assets, splits=["TRAIN"])


def test_observations_read_from_the_bundle_only(tmp_path):
    campaign, assets = build_campaign(tmp_path, _runs()[:1])
    (campaign / "raw" / "r-train" / "observations.json").write_text('{"observations": [{"request_id": "x"}]}')
    out = cr.load_rows(campaign, assets, splits=["TRAIN"])
    assert out.rows[0].scheduled_offset_s == 0.0 and out.rows[0].arrival_s > 12000
