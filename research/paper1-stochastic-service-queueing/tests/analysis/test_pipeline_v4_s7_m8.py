"""S7 and M8 FINAL blocks (Category A, reviewer ruling 2026-12-07 C.4; phase-1 audit §6, C6).

Block-level assertions that do not need ``evaluate_final_v4``; the end-to-end test
``test_evaluate_final_v4_wires_s7_and_m8_end_to_end`` belongs to Plan D Task 10.
Signed rules wired: sample-size record 2026-12-04 §5 S7, §6D.9 (S7); DR-4 §4 M8, DR-3 R3.11 (M8).
"""

from __future__ import annotations

import copy
import hashlib
import math
import shutil
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.main import pipeline_v4 as pv4
from analysis.preregistered import s7_capacity_sensitivity as s7
from tests.analysis.test_s7_capacity_sensitivity import MEAS, _fake_predictions, _primary

ROOT = Path(__file__).resolve().parents[2]
FIVE = (
    "analysis/preregistered/s7_capacity_sensitivity.py",
    "analysis/preregistered/diagnostics_v4.py",
    "analysis/preregistered/measurement_checks_v4.py",
    "analysis/preregistered/measurement_report_v4.py",
    "analysis/main/service_rate.py",
)


def test_s7_block_status_cells_labels_factors_and_host_change():
    primary = _primary()
    before = copy.deepcopy(primary)
    block = pv4.s7_block_v4(measured=MEAS, predict=_fake_predictions, primary_verdicts=primary,
                            wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=0.97,
                            host_changed_run_ids={"E3:0.92-seed103"})
    assert block["status"] == "COMPUTED"
    assert block["cells"] == ["E3:0.85", "E3:0.92"]
    assert block["factors"] == {"wald_lower": pytest.approx(1 - 1.96 / math.sqrt(16000)),
                                "wald_upper": pytest.approx(1 + 1.96 / math.sqrt(16000)), "s6_ratio": 0.97}
    labels = {v for cell in block["labels"].values() for model in cell.values() for v in model.values()}
    assert labels == {"ROBUST", "CAPACITY_SENSITIVE"}
    assert block["labels"]["E3:0.92"]["L1"]["mean"] == "CAPACITY_SENSITIVE"
    assert block["host_change"]["E3:0.92"] == {"marked": True, "runs": ["E3:0.92-seed103"]}
    assert block["host_change"]["E3:0.85"]["marked"] is False
    # the primary verdicts are reported unchanged and the caller's mapping is untouched
    assert block["primary_verdicts"] == before and primary == before
    assert block["primary_verdicts_changed"] is False


def test_s7_block_not_computed_without_a_wald_interval():
    block = pv4.s7_block_v4(measured=MEAS, predict=_fake_predictions, primary_verdicts=_primary(),
                            wald={"status": "NOT_COMPUTED", "reason": "D16 below the gate"}, s6_ratio=None)
    assert block["status"] == "NOT_COMPUTED" and block["labels"] is None


def test_s7_reads_the_replicate_mean_headline_of_the_closing_report():
    """Record 1 of 2026-12-07 §2: S7's S6 ratio is the closing report's headline (replicate means), not a
    per-seed ratio."""
    from paper1 import nvidia_calibration as cal
    from paper1 import nvidia_capacity_qualification as cq

    def entry(rep, seed, mu):
        return {"replicate": rep, "seed": seed, "status": cq.STATUS_RESOLVED, "reason": None,
                "qualification_completions": 1600, "mu16_rps": mu}

    opening_entries = [entry(1, 1101, 10.0), entry(2, 1102, 10.0)]
    opening = cal.capacity_report_to_dict(cq.build_capacity_report_v3(
        model_id="main7b", entries=opening_entries,
        aggregate=cq.aggregate_replicates(opening_entries, qualification_completions=1600),
        qualification_completions=1600, source_sha256="1" * 64, config_sha256="2" * 64,
        runtime_sha256="3" * 64, raw_file_inventory=None))
    closing_entries = [entry(1, 1101, 9.0), entry(2, 1102, 10.4)]
    report = cq.build_closing_check_report(
        model_id="main7b", opening=opening, opening_sha256="a" * 64, entries=closing_entries,
        aggregate=cq.aggregate_replicates(closing_entries, qualification_completions=1600),
        qualification_completions=1600)
    ratio = pv4.s6_ratio_from_closing_report(report)
    assert ratio == pytest.approx(9.7 / 10.0)
    assert [p["ratio"] for p in report["paired"]] == [pytest.approx(0.9), pytest.approx(1.04)]
    block = pv4.s7_block_v4(measured=MEAS, predict=_fake_predictions, primary_verdicts=_primary(),
                            wald=s7.mu16_wald_interval(16000, 1.5), s6_ratio=ratio)
    assert block["factors"]["s6_ratio"] == pytest.approx(0.97)
    assert pv4.s6_ratio_from_closing_report({**report, "ratio": None}) is None
    with pytest.raises(ValueError, match="replicate means"):
        pv4.s6_ratio_from_closing_report({**report, "pairing": "SEED_1101"})


class _SpyRow(dict):
    """A record that remembers which fields were read."""

    def __init__(self, *a, seen: set[str], **kw):
        super().__init__(*a, **kw)
        self._seen = seen

    def __getitem__(self, key):
        self._seen.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._seen.add(key)
        return super().get(key, default)


def _final(seen: set[str]):
    # two E3 loads, two runs each; prompt "a" (mark 64) repeats with equal N, "x" (4096) differs
    inv, recs = {}, {}
    plan = {"e3-0.85-s1": [("a", 64, 10), ("x", 4096, 400)], "e3-0.85-s2": [("a", 64, 10), ("x", 4096, 380)],
            "e3-0.92-s1": [("a", 64, 12), ("x", 4096, 100)], "e3-0.92-s2": [("a", 64, 12), ("x", 4096, 100)],
            "e5-s1": [("a", 64, 11)]}
    for run, items in plan.items():
        recs[run] = []
        for i, (prompt, mark, n) in enumerate(items):
            rid = f"{run}-measurement-{i:05d}"
            inv[rid] = {"prompt_id": prompt, "l_bin": mark}
            recs[run].append(_SpyRow({"request_id": rid, "output_tokens": n, "service_s": 1.0, "total_s": 2.0,
                                      "wait_s": 1.0, "completed": True}, seen=seen))
    loads = {"e3-0.85-s1": 0.85, "e3-0.85-s2": 0.85, "e3-0.92-s1": 0.92, "e3-0.92-s2": 0.92}
    return recs, inv, loads


def test_m8_final_reported_per_load_and_reads_only_n_and_the_join_key():
    seen: set[str] = set()
    recs, inv, loads = _final(seen)
    rep = pv4.m8_final_v4(recs, inventory_by_request=inv, repeat_subset={64: ["a"], 4096: ["x"]},
                          load_by_run=loads)
    assert rep["status"] == "REPORTED" and rep["gate"] is None
    assert set(rep["by_e3_load"]) == {"0.85", "0.92"}
    assert all(b["status"] == "REPORTED" for b in rep["by_e3_load"].values())
    assert rep["by_e3_load"]["0.85"]["runs"] == ["e3-0.85-s1", "e3-0.85-s2"]
    assert rep["by_e3_load"]["0.85"]["per_mark"]["4096"]["share_identical_n"] == 0.0
    assert rep["by_e3_load"]["0.92"]["per_mark"]["4096"]["share_identical_n"] == 1.0
    assert rep["all_runs"]["runs"] == sorted(recs)  # all FINAL runs, E5 included
    # prompt_id and l_bin come from the inventory; from the records only N and the join key
    assert seen == {"request_id", "output_tokens"}


def test_m8_final_refuses_a_request_outside_the_inventory_and_unknown_runs():
    recs, inv, loads = _final(set())
    inv.pop(next(iter(inv)))
    with pytest.raises(ValueError, match="not in the measurement inventory"):
        pv4.m8_final_v4(recs, inventory_by_request=inv, repeat_subset={64: ["a"]}, load_by_run=loads)
    recs, inv, _ = _final(set())
    with pytest.raises(ValueError, match="not FINAL runs"):
        pv4.m8_final_v4(recs, inventory_by_request=inv, repeat_subset={64: ["a"]}, load_by_run={"nope": 0.85})


def test_the_five_modules_are_in_the_source_inventory():
    assert set(FIVE) <= set(sm.REQUIRED_ANALYSIS_SOURCE_FILES)


def _inventory_sha(root: Path) -> str:
    digests, lock = sm.compute_analysis_source_digests(root)
    return hashlib.sha256(repr((sorted(digests.items()), lock)).encode()).hexdigest()


@pytest.mark.parametrize("module", ["analysis/preregistered/s7_capacity_sensitivity.py",
                                    "analysis/preregistered/measurement_checks_v4.py"])
def test_source_inventory_changes_when_s7_or_m8_bytes_change(tmp_path, module):
    """The receipt's source inventory (the analysis code hash of Plan D Task 7) covers S7 and M8."""
    for rel in (*sm.REQUIRED_ANALYSIS_SOURCE_FILES, sm.DEPENDENCY_LOCK_RELPATH):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    before = _inventory_sha(tmp_path)
    with (tmp_path / module).open("a", encoding="utf-8") as fh:
        fh.write("\n# changed\n")
    assert _inventory_sha(tmp_path) != before


@pytest.mark.parametrize("module", ["analysis/preregistered/s7_capacity_sensitivity.py",
                                    "analysis/main/pipeline_v4.py", "analysis/adapter/selection_bundles.py"])
def test_analysis_code_hash_changes_when_a_v4_chain_module_changes(tmp_path, module):
    """Plan D Task 7: the analysis code hash (= receipt source_inventory_sha256) covers the v4 chain."""
    for rel in (*sm.REQUIRED_ANALYSIS_SOURCE_FILES, sm.DEPENDENCY_LOCK_RELPATH):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    before = pv4.analysis_code_hash(project_root=tmp_path)
    assert before == pv4.analysis_code_hash()  # same bytes, same hash
    with (tmp_path / module).open("a", encoding="utf-8") as fh:
        fh.write("\n# changed\n")
    assert pv4.analysis_code_hash(project_root=tmp_path) != before
