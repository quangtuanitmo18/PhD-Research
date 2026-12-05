"""H1b SCV1 with a request-bootstrap interval and its predicted direction (DR-1 H1b; sample-size record
2026-12-04 §6A.1 row H1b, §6A.4). TRAIN CL-MIX1 K01 seeds 11 and 29 only; written before FINAL."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from analysis.preregistered import h1b_scv1 as h
from tests.analysis.campaign_fixture import RunSpec, build_campaign


def test_constants() -> None:
    assert (h.STAGE, h.CELL, h.SEEDS, h.MODEL) == ("CL-MIX1", "K01", (11, 29), "main7b")
    assert h.REPETITIONS == 2000
    assert h.SEED_LABEL == "20261013|H1b-SCV1"
    assert h.RULE_RECORD == "docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md"


def test_scv_by_hand():
    assert h.scv([1.0, 2.0, 3.0, 4.0]) == pytest.approx((5.0 / 3.0) / 6.25)


def test_direction_rules():
    assert h.predicted_direction([0.80, 0.95]) == "L1_OVER_PREDICTS_P99_AT_0_92"
    assert h.predicted_direction([1.02, 1.30]) == "L1_UNDER_PREDICTS_P99_AT_0_92"
    assert h.predicted_direction([0.90, 1.10]) == "NOT_APPLICABLE"
    assert h.predicted_direction([0.90, 1.00]) == "NOT_APPLICABLE"   # contains 1


def test_interval_is_deterministic_and_covers_the_truth():
    rng = random.Random(3)
    lognorm = [math.exp(rng.gauss(0.0, 1.0)) for _ in range(2000)]   # SCV = e - 1 = 1.718
    a = h.scv1_interval(lognorm, repetitions=400)
    b = h.scv1_interval(lognorm, repetitions=400)
    assert a == b and a["ci95"][0] > 1.0
    assert a["n"] == 2000 and a["repetitions"] == 400
    assert a["method"] == "REQUEST_BOOTSTRAP_PERCENTILE_HF7"
    assert a["scv1"] == pytest.approx(h.scv(lognorm))
    capped = [min(v, 1.5) for v in lognorm]
    assert h.scv1_interval(capped, repetitions=400)["ci95"][1] < 1.0


def _attempts(prefix: str, s_values: list[float]) -> list[tuple]:
    return [(f"{prefix}-{i}", "F1", 64, 1024, 100, "stop", s) for i, s in enumerate(s_values)]


def _tree(tmp_path: Path, *, with_seed29: bool = True) -> tuple[Path, Path]:
    rng = random.Random(7)
    s11 = [1000.0 * math.exp(rng.gauss(0.0, 0.3)) for _ in range(40)]
    s29 = [1000.0 * math.exp(rng.gauss(0.0, 0.3)) for _ in range(40)]
    runs = [
        RunSpec("k01-s11", "K01", "TRAIN", 11, "NATURAL_EOS", _attempts("a", s11), stage="CL-MIX1"),
        RunSpec("k01-s47", "K01", "SELECTION", 47, "NATURAL_EOS", _attempts("b", [99999.0] * 40), stage="CL-MIX1"),
        RunSpec("k02-s11", "K02", "TRAIN", 11, "NATURAL_EOS", _attempts("c", [99999.0] * 40), stage="CL-MIX1"),
    ]
    if with_seed29:
        runs.append(RunSpec("k01-s29", "K01", "TRAIN", 29, "NATURAL_EOS", _attempts("d", s29), stage="CL-MIX1"))
    return build_campaign(tmp_path, runs)


def test_campaign_selection_and_seed_check(tmp_path: Path, monkeypatch) -> None:
    campaign, assets = _tree(tmp_path)
    monkeypatch.setattr(h, "REPETITIONS", 200)
    out = h.h1b_from_campaign(campaign, assets)
    assert out["run_ids"] == ["k01-s11", "k01-s29"]
    assert out["n"] == 80
    assert out["written_before_final_collection"] is True
    assert len(out["ledger_sha256"]) == 64
    assert out["direction"] == h.predicted_direction(out["ci95"])
    assert out["direction"] == "L1_OVER_PREDICTS_P99_AT_0_92"  # SCV of a lognormal(0, 0.3) ~ 0.09
    other = tmp_path / "other"
    other.mkdir()
    campaign2, assets2 = _tree(other, with_seed29=False)
    with pytest.raises(ValueError, match="11 and 29"):
        h.h1b_from_campaign(campaign2, assets2)


def test_cli_writes_once_and_prints_only_direction_and_interval(tmp_path: Path, monkeypatch, capsys) -> None:
    campaign, assets = _tree(tmp_path)
    monkeypatch.setattr(h, "REPETITIONS", 200)
    out = tmp_path / "h1b.json"
    argv = ["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]
    assert h.main(argv) == 0
    printed = json.loads(capsys.readouterr().out)
    assert set(printed) == {"direction", "ci95"}
    body = json.loads(out.read_text("utf-8"))
    assert body["direction"] == printed["direction"] and body["ci95"] == printed["ci95"]
    assert body["rule_record"] == h.RULE_RECORD
    assert h.main(argv) == 2


def test_written_before_final_claim_is_timestamped_and_attributed(tmp_path: Path, monkeypatch) -> None:
    # review m-1: the claim can be checked against the FINAL collection start in the ledger
    campaign, assets = _tree(tmp_path)
    monkeypatch.setattr(h, "REPETITIONS", 50)
    out = h.h1b_from_campaign(campaign, assets)
    assert out["written_before_final_collection"] is True
    assert out["computed_at_utc"].endswith("+00:00") and "T" in out["computed_at_utc"]  # sealed_final.utc_now
    assert "§6A.4" in out["written_before_final_asserted_by"]


def test_cli_refusals_exit_2(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(h, "REPETITIONS", 50)
    campaign, assets = _tree(tmp_path)
    (campaign / "REHEARSAL_NOT_EVIDENCE").write_text("rehearsal\n")  # review m-5: analysis_guard
    out = tmp_path / "h1b.json"
    assert h.main(["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]) == 2
    assert not out.exists()
