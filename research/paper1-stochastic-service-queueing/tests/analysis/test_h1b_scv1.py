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


# --- Prompt-cluster sensitivity (record 2 of 2026-12-07 §5.2; reviewer ruling 2026-12-08, task A6) ---------


def test_primary_request_interval_is_pinned_before_the_cluster_sensitivity_was_added() -> None:
    # Value computed on 9472592 (before A6): the request bootstrap must not move (record 2 §5.1, §5.2).
    rng = random.Random(5)
    values = [math.exp(rng.gauss(0.0, 0.8)) for _ in range(300)]
    assert h.scv1_interval(values, repetitions=500) == {
        "n": 300, "scv1": 0.966303590799243, "ci95": [0.7854305905468476, 1.1113163659834888],
        "repetitions": 500, "method": "REQUEST_BOOTSTRAP_PERCENTILE_HF7",
    }


def _clusters() -> list[tuple[str, float]]:
    # cluster p<i> has i + 1 rows with values unique to it; rows are interleaved as two seeds would be
    rows = [(f"p{i}", 100.0 * i + j + 1.0) for i in range(12) for j in range(i + 1)]
    return sorted(rows, key=lambda r: (r[1] % 3, r[0]))


def test_cluster_bootstrap_resamples_clusters_whole(monkeypatch) -> None:
    rows = _clusters()
    members: dict[str, list[float]] = {}
    for pid, s in rows:
        members.setdefault(pid, []).append(s)
    owner = {s: pid for pid, s in rows}
    seen: list[list[float]] = []
    real_scv = h.scv

    def spy(values):
        seen.append(list(values))
        return real_scv(values)

    monkeypatch.setattr(h, "scv", spy)
    out = h.scv1_cluster_interval([p for p, _ in rows], [s for _, s in rows], repetitions=50)
    assert len(seen) == 1 + 50                       # the point estimate, then one value per draw
    assert sorted(seen[0]) == sorted(s for _, s in rows)
    for draw in seen[1:]:
        counts: dict[float, int] = {}
        for s in draw:
            counts[s] = counts.get(s, 0) + 1
        picked: dict[str, set[int]] = {}
        for s, k in counts.items():
            picked.setdefault(owner[s], set()).add(k)
        multiplicity = 0
        for pid, ks in picked.items():
            assert len(ks) == 1                       # every row of a drawn prompt appears equally often
            assert set(counts).issuperset(members[pid])   # ... and none of its rows is missing
            multiplicity += next(iter(ks))
        assert multiplicity == len(members)           # as many clusters drawn as there are prompts
    assert out["n"] == len(rows) and out["clusters"] == 12
    assert out["method"] == "PROMPT_CLUSTER_BOOTSTRAP_PERCENTILE_HF7"
    assert out["decides_h1b"] is False


def test_cluster_bootstrap_is_deterministic_and_seeded_separately() -> None:
    rows = _clusters()
    ids, s = [p for p, _ in rows], [v for _, v in rows]
    a = h.scv1_cluster_interval(ids, s, repetitions=200)
    b = h.scv1_cluster_interval(list(reversed(ids)), list(reversed(s)), repetitions=200)
    assert a == b                                     # row order does not matter (clusters sorted by id)
    assert a["seed_label"] == h.CLUSTER_SEED_LABEL != h.SEED_LABEL
    assert a["scv1"] == pytest.approx(h.scv(s))
    with pytest.raises(ValueError, match="same length"):
        h.scv1_cluster_interval(ids[:-1], s, repetitions=10)
    with pytest.raises(ValueError, match="two prompt"):
        h.scv1_cluster_interval(["p"] * 5, [1.0, 2.0, 3.0, 4.0, 5.0], repetitions=10)


def test_campaign_reports_the_cluster_sensitivity_beside_the_primary_interval(tmp_path: Path, monkeypatch) -> None:
    rng = random.Random(11)
    shared = [(f"q-{i}", 1000.0 * math.exp(rng.gauss(0.0, 0.3))) for i in range(30)]
    s29 = [(pid, 1000.0 * math.exp(rng.gauss(0.0, 0.3))) for pid, _ in shared]
    rows = [
        RunSpec("k01-s11", "K01", "TRAIN", 11, "NATURAL_EOS",
                [(p, "F1", 64, 1024, 100, "stop", v) for p, v in shared], stage="CL-MIX1"),
        RunSpec("k01-s29", "K01", "TRAIN", 29, "NATURAL_EOS",
                [(p, "F1", 64, 1024, 100, "stop", v) for p, v in s29], stage="CL-MIX1"),
    ]
    campaign, assets = build_campaign(tmp_path, rows)
    monkeypatch.setattr(h, "REPETITIONS", 200)
    out = h.h1b_from_campaign(campaign, assets)
    service = [v / 1000.0 for _, v in shared] + [v / 1000.0 for _, v in s29]
    primary = h.scv1_interval(service, repetitions=200)
    assert {k: out[k] for k in primary} == primary    # the primary interval and fields are unchanged
    assert out["direction"] == h.predicted_direction(primary["ci95"])
    sens = out["prompt_cluster_sensitivity"]
    assert sens["clusters"] == 30 and sens["n"] == 60  # one cluster per prompt, both seeds in it
    assert sens["decides_h1b"] is False
    assert sens["record"] == h.CLUSTER_RECORD
    assert sens == h.scv1_cluster_interval([p for p, _ in shared] * 2, service, repetitions=200)


# --- Reviewer round-19 ruling item 66: one K01 run lost (not COMPLETE, no L5 rerun still due) -------------------

DEV_ID = "nvidia-campaign-v4-dev"


def _k01(seed: int) -> str:
    return f"{DEV_ID}-main7b-CL-MIX1-K01-NATURAL_EOS-seed{seed}"


def _lost_tree(tmp_path: Path, *, status: str = "PARTIAL", reason: str | None = "BUDGET_CEILING_EXCEEDED",
               attempts: int | None = None) -> tuple[Path, Path]:
    rng = random.Random(11)
    s11 = [1000.0 * math.exp(rng.gauss(0.0, 0.3)) for _ in range(40)]
    s29 = [1000.0 * math.exp(rng.gauss(0.0, 0.3)) for _ in range(40)]
    runs = [
        RunSpec(_k01(11), "K01", "TRAIN", 11, "NATURAL_EOS", _attempts("a", s11), stage="CL-MIX1"),
        RunSpec(_k01(29), "K01", "TRAIN", 29, "NATURAL_EOS", _attempts("d", s29), stage="CL-MIX1", status=status),
        # a third TRAIN seed of another cell and a top-up-like extra run: never read in the place of seed 29
        RunSpec(f"{DEV_ID}-main7b-CL-MIX1-K02-NATURAL_EOS-seed29", "K02", "TRAIN", 29, "NATURAL_EOS",
                _attempts("c", [99999.0] * 40), stage="CL-MIX1"),
    ]
    campaign, assets = build_campaign(tmp_path, runs, campaign_id=DEV_ID)
    ledger_path = campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["runs"][_k01(29)]["reason"] = reason
    if attempts is not None:
        ledger["runs"][_k01(29)]["attempts"] = [{"n": i} for i in range(attempts)]
    ledger_path.write_text(json.dumps(ledger))
    return campaign, assets


@pytest.mark.parametrize("status", ["PARTIAL", "FAILED"])
def test_a_lost_k01_run_gives_a_not_evaluated_report_naming_it(tmp_path: Path, monkeypatch, status: str) -> None:
    campaign, assets = _lost_tree(tmp_path, status=status)
    monkeypatch.setattr(h, "REPETITIONS", 50)
    out = h.h1b_from_campaign(campaign, assets)
    assert out["status"] == h.NOT_EVALUATED == "NOT_EVALUATED"
    assert out["schema_version"] == h.SCHEMA_VERSION  # the schema freeze --pre-final-gate accepts
    assert out["reason"].startswith(h.K01_RUN_LOST) and _k01(29) in out["reason"]
    assert out["lost_runs"] == [{"run_id": _k01(29), "seed": 29, "ledger_status": status,
                                 "ledger_reason": "BUDGET_CEILING_EXCEEDED"}]
    # never computed on other data: no SCV, no interval, no direction, no cluster sensitivity
    for key in ("scv1", "ci95", "direction", "n", "prompt_cluster_sensitivity", "repetitions"):
        assert key not in out
    assert out["run_ids"] == [_k01(11)] and len(out["ledger_sha256"]) == 64


def test_the_cli_writes_the_not_evaluated_report_and_prints_its_reason(tmp_path: Path, capsys) -> None:
    campaign, assets = _lost_tree(tmp_path)
    out = tmp_path / "h1b.json"
    assert h.main(["--campaign-dir", str(campaign), "--asset-root", str(assets), "--out", str(out)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["status"] == "NOT_EVALUATED" and _k01(29) in printed["reason"]
    assert json.loads(out.read_text("utf-8"))["status"] == "NOT_EVALUATED"


def test_a_k01_run_with_an_l5_rerun_still_due_is_refused(tmp_path: Path) -> None:
    # FAILED WARMUP_TIMEOUT after one attempt: run-limits L5 reruns it at the end of the campaign; DEV is not complete
    campaign, assets = _lost_tree(tmp_path, status="FAILED", reason="WARMUP_TIMEOUT", attempts=1)
    with pytest.raises(ValueError, match="L5 rerun is still due"):
        h.h1b_from_campaign(campaign, assets)
    # after the rerun (two attempts) it is lost
    other = tmp_path / "after"
    other.mkdir()
    campaign2, assets2 = _lost_tree(other, status="FAILED", reason="WARMUP_TIMEOUT", attempts=2)
    assert h.h1b_from_campaign(campaign2, assets2)["status"] == "NOT_EVALUATED"


def test_a_k01_run_not_yet_run_is_refused(tmp_path: Path) -> None:
    campaign, assets = _lost_tree(tmp_path, status="PLANNED_NOT_STARTED", reason=None)
    with pytest.raises(ValueError, match="not lost"):
        h.h1b_from_campaign(campaign, assets)


def test_both_k01_runs_lost_name_both(tmp_path: Path) -> None:
    campaign, assets = _lost_tree(tmp_path)
    ledger_path = campaign / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["runs"][_k01(11)].update(status="FAILED", reason="DRAIN_FAILED")
    ledger_path.write_text(json.dumps(ledger))
    out = h.h1b_from_campaign(campaign, assets)
    assert out["status"] == "NOT_EVALUATED" and [e["seed"] for e in out["lost_runs"]] == [11, 29]
    assert _k01(11) in out["reason"] and _k01(29) in out["reason"] and out["run_ids"] == []
