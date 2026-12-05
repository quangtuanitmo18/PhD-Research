"""S6 closing capacity check (signed sample-size record 2026-12-04 §5, form (i)).

Two closed-loop k = 16 replicates per model (seeds 1101 and 1102, TRAIN pool, mark-balanced, at least
1 600 completions at c = 16) after that model's last FINAL run. The reference is the opening value
(the DEV capacity report bound by the FINAL campaign); a difference above 5 % is reported and never
acted on; results go under ``closing/`` and never into the qualification files.
"""

from __future__ import annotations

from typing import Any

import pytest

from paper1 import nvidia_calibration as cal
from paper1 import nvidia_capacity_qualification as cq


def _entry(replicate: int, seed: int, mu: float | None, *, status: str = cq.STATUS_RESOLVED) -> dict[str, Any]:
    return {"replicate": replicate, "seed": seed, "status": status,
            "reason": None if status == cq.STATUS_RESOLVED else cq.REASON_D16_SHORT,
            "qualification_completions": 1600, "mu16_rps": mu}


def _opening_dict(mu: list[float], *, completions: int = 1600, model_id: str = "main7b") -> dict[str, Any]:
    entries = [_entry(i, seed, value) for i, (seed, value) in enumerate(zip(cq.QUALIFICATION_SEEDS, mu), start=1)]
    agg = cq.aggregate_replicates(entries, qualification_completions=completions)
    report = cq.build_capacity_report_v3(
        model_id=model_id, entries=entries, aggregate=agg, qualification_completions=completions,
        source_sha256="1" * 64, config_sha256="2" * 64, runtime_sha256="3" * 64, raw_file_inventory=None,
    )
    return cal.capacity_report_to_dict(report)


def test_closing_constants() -> None:
    assert cq.CLOSING_DIRNAME == "closing"
    assert cq.CLOSING_REPLICATES == 2
    assert cq.CLOSING_REPORT_SCHEMA == "paper1-nvidia-closing-capacity-v1"
    assert cq.CLOSING_REPORT_ABOVE == 0.05
    assert cq.S6_OPENING_CAMPAIGN == {"main7b": "nvidia-campaign-v4-dev", "external3b": "nvidia-campaign-v4-dev-3b"}


def test_closing_report_pairs_seed_1101_and_never_acts() -> None:
    opening = _opening_dict(mu=[10.0])  # main campaign opening: one replicate, seed 1101
    entries = [_entry(1, 1101, 10.6), _entry(2, 1102, 10.4)]
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=entries, aggregate=agg, qualification_completions=1600)
    assert rep["schema"] == "paper1-nvidia-closing-capacity-v1"
    assert rep["model_id"] == "main7b"
    assert [p["seed"] for p in rep["paired"]] == [1101]
    assert rep["paired"][0]["opening_mu16_rps"] == pytest.approx(10.0)
    assert rep["paired"][0]["closing_mu16_rps"] == pytest.approx(10.6)
    assert rep["paired"][0]["relative_change"] == pytest.approx(0.06)
    assert rep["relative_change"] == pytest.approx(0.05) and rep["reported_above_5pct"] is False
    assert rep["action"] == "NONE_DESCRIPTIVE" and rep["protocol"]["seeds"] == [1101, 1102]
    assert rep["protocol"] == {"k": 16, "seeds": [1101, 1102], "qualification_completions": 1600,
                               "method": "CLOSED_LOOP_MU16", "pool_split": "TRAIN"}
    assert rep["opening"] == {"capacity_sha256": "a" * 64, "lambda_cap_hat_rps": pytest.approx(10.0),
                              "replicates": [{"seed": 1101, "mu16_rps": pytest.approx(10.0)}]}
    assert rep["closing"] == {"replicates": entries, "aggregate": agg}
    assert rep["status"] == cq.STATUS_RESOLVED


def test_closing_report_flags_a_drift_above_5pct_and_keeps_unresolved() -> None:
    opening = _opening_dict(mu=[10.0])
    entries = [_entry(1, 1101, 9.4), _entry(2, 1102, 9.4)]
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=entries, aggregate=agg, qualification_completions=1600)
    assert rep["relative_change"] == pytest.approx(-0.06)
    assert rep["reported_above_5pct"] is True
    assert rep["action"] == "NONE_DESCRIPTIVE"  # reported, never acted on (§5)

    unresolved = [_entry(1, 1101, 9.9), _entry(2, 1102, None, status=cq.STATUS_UNRESOLVED)]
    agg = cq.aggregate_replicates(unresolved, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=unresolved, aggregate=agg, qualification_completions=1600)
    assert rep["status"] == cq.STATUS_UNRESOLVED
    assert rep["relative_change"] is None and rep["reported_above_5pct"] is False
    assert rep["action"] == "NONE_DESCRIPTIVE"
    # the resolved closing replicate of seed 1101 is still paired with the opening
    assert [p["seed"] for p in rep["paired"]] == [1101]
    assert rep["paired"][0]["relative_change"] == pytest.approx(-0.01)


# ---- Task 3: the ``closing`` stage scope in evidence and export ------------------------------------


def test_closing_stage_manifest_and_authorization_round_trip() -> None:
    from paper1.nvidia_evidence import (
        build_stage_manifest,
        validate_authorization,
        verify_manifest_integrity,
    )

    cid = "nvidia-campaign-v4-final"
    stage = build_stage_manifest(
        campaign_id=cid, stage_scope="closing", source_sha256="1" * 64, config_sha256="2" * 64,
        runtime_sha256="3" * 64, max_seconds=3600.0, max_usd=15.0,
    )
    assert stage["stage_scope"] == "closing"
    assert verify_manifest_integrity(stage, campaign_id=cid, expected_stage_scope="closing") == stage["manifest_sha256"]
    with pytest.raises(ValueError, match="stage_scope mismatch"):
        verify_manifest_integrity(stage, campaign_id=cid, expected_stage_scope="estimate")
    with pytest.raises(ValueError, match="stage_scope must be"):
        build_stage_manifest(campaign_id=cid, stage_scope="final", source_sha256="1" * 64,
                             config_sha256="2" * 64, runtime_sha256="3" * 64, max_seconds=1.0, max_usd=1.0)

    auth = {"schema_version": "paper1-nvidia-authorization-v1", "manifest_sha256": stage["manifest_sha256"],
            "run_scope": cid, "stage_scope": "closing", "max_seconds": 3600.0, "max_usd": 15.0}
    validated = validate_authorization(auth, manifest_sha256=stage["manifest_sha256"], run_scope=cid,
                                       expected_stage_scope="closing")
    assert validated["stage_scope"] == "closing"
    with pytest.raises(ValueError, match="cannot substitute for main authorization"):
        validate_authorization(auth, manifest_sha256=stage["manifest_sha256"], run_scope=cid,
                               expected_stage_scope="main")


def test_export_packs_closing_dir(tmp_path) -> None:
    import tarfile
    from pathlib import Path

    from paper1.nvidia_campaign import export_campaign_archive
    from paper1.nvidia_contract import expand_runs, load_campaign
    from tests.test_nvidia_campaign import FakeBackend, _make_test_runner

    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-closing", root_dir=tmp_path / "campaign",
        runs=expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[:2], backend=FakeBackend(),
    )
    runner.initialize_ledger()
    runner.resume_collection()
    closing = Path(runner.root_dir) / "closing"
    closing.mkdir()
    (closing / "capacity-closing-main7b.json").write_text('{"schema": "paper1-nvidia-closing-capacity-v1"}\n',
                                                         encoding="utf-8")
    archive_path, _sums = export_campaign_archive(runner.root_dir, tmp_path / "export")
    with tarfile.open(archive_path) as tf:
        names = tf.getnames()
    assert any(name.endswith("closing/capacity-closing-main7b.json") for name in names), names
