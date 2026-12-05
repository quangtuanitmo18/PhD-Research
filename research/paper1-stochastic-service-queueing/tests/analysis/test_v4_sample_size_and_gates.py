"""v4 S9: open-loop sample-size rule (DR-4 R4.6-R4.9) and coverage gates (DR-4 section 5)."""

from __future__ import annotations

import math
import random
from pathlib import Path

import pytest

from analysis.main.length_model import FinalSplitLeakageError, SplitIsolationError
from analysis.main.service_rate import ServiceRateEstimate
from analysis.preregistered import coverage_gates_v4 as cg
from analysis.preregistered import sample_size_open_loop as ss

ROOT = Path(__file__).resolve().parents[2]


def _ar1(n: int, phi: float, seed: int) -> list[float]:
    rng = random.Random(seed)
    x = 0.0
    out = []
    for _ in range(n):
        x = phi * x + rng.gauss(0.0, 1.0)
        out.append(x)
    return out


def test_signed_record_pin(tmp_path: Path) -> None:
    assert ss.check_rules_record(ROOT / ss.RULES_RECORD) == ss.SIGNED_RECORD_SHA256
    other = tmp_path / "dr4.md"
    other.write_text("edited", encoding="utf-8")
    with pytest.raises(ValueError, match="is not the signed DR-4"):
        ss.check_rules_record(other)


@pytest.mark.parametrize("phi", [0.0, 0.5, 0.8])
def test_iact_on_ar1_within_ten_percent(phi: float) -> None:
    n = 1_000_000
    true_tau = 0.5 * (1.0 + phi) / (1.0 - phi)
    got = ss.iact_batch_means(_ar1(n, phi, 7))
    assert (got["batch_length_short"], got["batch_length_long"]) == (1000, 10000)
    assert got["tau_short_batch"] == pytest.approx(true_tau, rel=0.10)
    assert got["tau"] == max(got["tau_short_batch"], got["tau_long_batch"])
    assert got["tau"] == pytest.approx(true_tau, rel=0.25)  # 100 long batches: noisier, never below short
    assert got["flags"] == []
    assert got["n_eff"] == pytest.approx(n / (2.0 * got["tau"]), rel=1e-12)


def test_batch_lengths_are_exact_integer_roots() -> None:
    assert ss.batch_lengths(5000) == (70, 292)  # 292^3 = 24 897 088 <= 25 000 000 < 293^3
    assert ss.batch_lengths(1_000_000) == (1000, 10000)
    assert ss.batch_lengths(999_999) == (999, 9999)
    assert ss.batch_lengths(125) == (11, 25)


def test_short_batch_underestimates_a_long_correlation_time_and_the_run_is_flagged() -> None:
    phi = 0.99  # true tau = 99.5; a batch of 70 is shorter than the correlation time
    got = ss.iact_batch_means(_ar1(5000, phi, 11))
    assert got["tau_short_batch"] < 0.5 * 99.5
    assert got["tau_long_batch"] > 1.5 * got["tau_short_batch"]
    assert got["tau"] == got["tau_long_batch"]
    assert got["flags"] == ["TAU_UNSTABLE"]
    assert got["ratio_long_to_short"] == pytest.approx(got["tau_long_batch"] / got["tau_short_batch"])
    hand = [1.0, 2.0, 3.0, 4.0] * 25  # period 4: every batch of 10 or 21 has nearly the same mean
    flat = ss.iact_batch_means(hand)
    assert flat["tau"] == 0.5 and flat["flags"] == []


def test_signed_batch_note_pin(tmp_path: Path) -> None:
    assert ss.check_batch_note(ROOT / ss.BATCH_NOTE) == ss.BATCH_NOTE_SHA256
    other = tmp_path / "note.md"
    other.write_text("edited", encoding="utf-8")
    with pytest.raises(ValueError, match="is not the signed R4.6 note"):
        ss.check_batch_note(other)


FLOORS = {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 5000, 0.85: 2000, 0.92: 10000}  # sample-size record 2026-12-04 §4 B1


def test_signed_allocation_addendum_pin(tmp_path: Path) -> None:
    assert ss.check_allocation_addendum(ROOT / ss.ALLOCATION_ADDENDUM) == ss.ALLOCATION_ADDENDUM_SHA256
    other = tmp_path / "addendum.md"
    other.write_text("edited", encoding="utf-8")
    with pytest.raises(ValueError, match="is not the signed R4.6 addendum"):
        ss.check_allocation_addendum(other)


def test_allocation_only_pilot_0_92_unstable_takes_b2_eight_seeds() -> None:
    chosen = {**FLOORS, 0.85: 20000, 0.92: 20000}
    res = ss.allocate(chosen, unstable_pilot_loads=[0.92])
    # B2: 0.85 and 0.92 take 8 x 10 333 = 2 * 82 664 = 165 328; lower loads 6 * 8 000 = 48 000
    assert res["n_by_load"] == {**FLOORS, 0.85: 10333, 0.92: 10333}  # sample-size record 2026-12-04 §4 B2
    assert res["seeds_by_load"] == {0.20: 6, 0.40: 6, 0.60: 6, 0.75: 6, 0.85: 8, 0.92: 8}  # sample-size record 2026-12-04 §4 B2
    assert res["held_at_floor_tau_unstable"] == [] and res["r4_8b_applicable_at"] == []
    assert res["total_completions"] == 6 * 8000 + 2 * 8 * 10333 == 213328  # sample-size record 2026-12-04 §4 B2
    assert res["remainder_unused"] == 220000 - 213328 == 6672  # sample-size record 2026-12-04 §4 B2
    assert res["flags"] == ["TAU_UNSTABLE_AT_TOP_LOAD", "B2_EIGHT_SEEDS_AT_0_85_AND_0_92",
                            "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE"]  # sample-size record 2026-12-04 §4 B2
    # lower loads keep their R4.8 values while they fit: 6 * 9 000 + 165 328 = 219 328 <= cap
    kept = ss.allocate({**chosen, 0.60: 2000}, unstable_pilot_loads=[0.92])
    assert kept["n_by_load"][0.60] == 2000 and kept["remainder_unused"] == 672  # sample-size record 2026-12-04 §4 B2
    # 6 * 12 000 + 165 328 = 237 328 > cap: 0.20-0.60 go to their floors (6 * 8 000 + 165 328 = 213 328)
    lowered = ss.allocate({**chosen, 0.60: 5000}, unstable_pilot_loads=[0.92])
    assert lowered["n_by_load"][0.60] == 1000  # sample-size record 2026-12-04 §4 B2
    assert (lowered["n_by_load"][0.92], lowered["n_by_load"][0.85]) == (10333, 10333)  # sample-size record 2026-12-04 §4 B2


def test_allocation_only_pilot_0_75_unstable_holds_the_lower_loads() -> None:
    chosen = {0.20: 20000, 0.40: 20000, 0.60: 20000, 0.75: 20000, 0.85: 5000, 0.92: 10000}
    res = ss.allocate(chosen, unstable_pilot_loads=[0.75])
    assert res["n_by_load"] == {**FLOORS, 0.85: 5000, 0.92: 10000}
    assert res["held_at_floor_tau_unstable"] == [0.20, 0.40, 0.60, 0.75]
    assert res["r4_8b_applicable_at"] == [0.85, 0.92] and res["flags"] == []
    assert res["total_completions"] == 6 * (8000 + 15000) == 138000  # sample-size record 2026-12-04 §4 B1
    # still over the cap after holding (6 * 48 000): rule 6 splits R = (220 000 - 6 * 8 000) / 6 = 28 666
    over = ss.allocate({**chosen, 0.85: 20000, 0.92: 20000}, unstable_pilot_loads=[0.75])
    assert over["n_by_load"] == {**FLOORS, 0.85: 14333, 0.92: 14333}  # sample-size record 2026-12-04 §4 B1
    assert over["total_completions"] == 6 * (8000 + 28666) == 219996  # sample-size record 2026-12-04 §4 B1
    assert over["r4_8b_applicable_at"] == []
    assert "CAP_RULE_6_APPLIED" in over["flags"] and "REMAINDER_SPLIT_BETWEEN_0_85_AND_0_92" in over["flags"]


def test_allocation_both_pilots_unstable() -> None:
    chosen = dict.fromkeys(ss.E3_LOADS, 20000)
    res = ss.allocate(chosen, unstable_pilot_loads=[0.75, 0.92])
    assert res["n_by_load"] == {**FLOORS, 0.85: 10333, 0.92: 10333}  # sample-size record 2026-12-04 §4 B2
    assert res["seeds_by_load"][0.85] == res["seeds_by_load"][0.92] == 8  # sample-size record 2026-12-04 §4 B2
    assert res["total_completions"] == 6 * 8000 + 2 * 8 * 10333 == 213328  # sample-size record 2026-12-04 §4 B2
    assert res["held_at_floor_tau_unstable"] == [0.20, 0.40, 0.60, 0.75]


def test_allocation_infeasible_remainder_lowers_low_loads_then_0_75() -> None:
    # B2 leaves (220 000 - 165 328) / 6 = 9 112 per run for 0.20-0.75 together
    # 25 000 > 9 112; low loads at 1 000 give 13 000 > 9 112: 0.75 goes to 5 000 too (8 000)
    step1 = ss.allocate({0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 10000, 0.85: 20000, 0.92: 20000},
                        unstable_pilot_loads=[0.92])
    assert step1["n_by_load"] == {**FLOORS, 0.85: 10333, 0.92: 10333}  # sample-size record 2026-12-04 §4 B2
    assert step1["flags"] == ["TAU_UNSTABLE_AT_TOP_LOAD", "B2_EIGHT_SEEDS_AT_0_85_AND_0_92",
                              "LOW_LOADS_LOWERED_TO_FLOOR", "TAIL_LOAD_BELOW_TOP_LOWERED_TO_FLOOR",
                              "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE"]  # sample-size record 2026-12-04 §4 B2
    # 50 000 > 9 112; low loads at 1 000 give 23 000 > 9 112: 0.75 too
    step2 = ss.allocate({0.20: 10000, 0.40: 10000, 0.60: 10000, 0.75: 20000, 0.85: 20000, 0.92: 20000},
                        unstable_pilot_loads=[0.92])
    assert step2["n_by_load"] == {**FLOORS, 0.85: 10333, 0.92: 10333}  # sample-size record 2026-12-04 §4 B2
    assert step2["flags"][:4] == ["TAU_UNSTABLE_AT_TOP_LOAD", "B2_EIGHT_SEEDS_AT_0_85_AND_0_92",
                                  "LOW_LOADS_LOWERED_TO_FLOOR", "TAIL_LOAD_BELOW_TOP_LOWERED_TO_FLOOR"]  # sample-size record 2026-12-04 §4 B2
    # 42 000 > 9 112; low loads at 1 000 give 15 000 > 9 112: 0.75 goes to its floor
    keep75 = ss.allocate({0.20: 10000, 0.40: 10000, 0.60: 10000, 0.75: 12000, 0.85: 20000, 0.92: 20000},
                         unstable_pilot_loads=[0.92])
    assert keep75["n_by_load"][0.75] == 5000  # sample-size record 2026-12-04 §4 B2
    assert (keep75["n_by_load"][0.92], keep75["n_by_load"][0.85]) == (10333, 10333)  # sample-size record 2026-12-04 §4 B2
    # 0.75 above its floor but the low loads alone free enough (3 000 + 6 000 = 9 000 <= 9 112)
    only_low = ss.allocate({0.20: 2000, 0.40: 2000, 0.60: 2000, 0.75: 6000, 0.85: 20000, 0.92: 20000},
                           unstable_pilot_loads=[0.92])
    assert only_low["n_by_load"][0.75] == 6000 and only_low["total_completions"] == 219328  # sample-size record 2026-12-04 §4 B2
    assert "TAIL_LOAD_BELOW_TOP_LOWERED_TO_FLOOR" not in only_low["flags"]  # sample-size record 2026-12-04 §4 B2
    for case in (step1, step2, keep75, only_low):
        assert case["total_completions"] <= 220000
        assert all(case["n_by_load"][load] >= FLOORS[load] for load in FLOORS)


def test_compute_applies_b2_on_an_unstable_pilot_0_92() -> None:
    rng = random.Random(9)
    pilots = {0.75: [math.exp(0.4 * rng.gauss(0, 1)) for _ in range(5000)],
              0.92: [math.exp(0.2 * v) for v in _ar1(5000, 0.99, 11)]}
    body = ss.compute(pilots, draws=50)
    assert body["iact"]["0.92"]["flags"] == ["TAU_UNSTABLE"] and body["iact"]["0.75"]["flags"] == []
    assert body["per_load"]["0.85"]["tau_flags"] == ["TAU_UNSTABLE"]
    cap = body["cap"]
    assert "B2_EIGHT_SEEDS_AT_0_85_AND_0_92" in cap["flags"]  # sample-size record 2026-12-04 §4 B2
    assert "REMAINDER_SPLIT_BETWEEN_0_85_AND_0_92" not in cap["flags"]  # sample-size record 2026-12-04 §4 B2
    assert cap["n_by_load"][0.85] == cap["n_by_load"][0.92] == 10333  # sample-size record 2026-12-04 §4 B2
    assert cap["total_completions"] <= 220000
    assert body["per_load"]["0.85"]["n_final"] == cap["n_by_load"][0.85]
    assert body["per_load"]["0.92"]["seeds_final"] == 8  # sample-size record 2026-12-04 §4 B2
    assert body["per_load"]["0.92"]["r4_8b"]["applied"] is False
    assert "sample-size record B2" in body["per_load"]["0.92"]["r4_8b"]["reason"]  # sample-size record 2026-12-04 §4 B2
    assert body["sample_size_record_sha256"] == ss.SAMPLE_SIZE_RECORD_SHA256
    assert body["declarations_before_final"] == [dict(d) for d in ss.DECLARATIONS_BEFORE_FINAL]
    assert body["batch_note_sha256"] == ss.BATCH_NOTE_SHA256
    assert body["allocation_addendum_sha256"] == ss.ALLOCATION_ADDENDUM_SHA256


def test_projection_shrinks_with_n_and_grows_with_correlation() -> None:
    rng = random.Random(3)
    iid = [math.exp(0.5 * rng.gauss(0.0, 1.0)) for _ in range(5000)]
    widths = [ss.projected_half_width(iid, n, 0.5, draws=300)["relative_half_width"] for n in ss.CANDIDATE_N]
    assert widths == sorted(widths, reverse=True)
    assert widths[0] > 1.5 * widths[-1]
    corr = [math.exp(0.3 * v) for v in _ar1(5000, 0.9, 4)]
    tau = ss.iact_batch_means(corr)["tau"]
    assert tau > 3.0
    blocked = ss.projected_half_width(corr, 5000, tau, draws=300)["relative_half_width"]
    naive = ss.projected_half_width(corr, 5000, 0.5, draws=300)["relative_half_width"]
    assert blocked > naive
    again = ss.projected_half_width(corr, 5000, tau, draws=300)["relative_half_width"]
    assert again == blocked  # seeded


def test_choice_respects_floors_and_source_load() -> None:
    proj = {n: {"relative_half_width": hw, "relative_se_run": hw / 1.96}
            for n, hw in zip(ss.CANDIDATE_N, (0.08, 0.05, 0.03, 0.02), strict=True)}
    assert ss.choose_n(0.40, proj) == {"n": 2000, "floor": 1000, "flags": []}  # sample-size record 2026-12-04 §4 B1
    assert ss.choose_n(0.92, proj) == {"n": 10000, "floor": 10000, "flags": ["RAISED_TO_FLOOR"]}
    wide = {n: {"relative_half_width": 0.3, "relative_se_run": 0.15} for n in ss.CANDIDATE_N}
    assert ss.choose_n(0.60, wide) == {"n": 20000, "floor": 1000, "flags": ["TARGET_NOT_MET"]}  # sample-size record 2026-12-04 §4 B1
    pilots = [0.75, 0.92]
    assert [ss.source_load(x, pilots) for x in ss.E3_LOADS] == [0.75, 0.75, 0.75, 0.75, 0.92, 0.92]
    with pytest.raises(ValueError, match="at or above"):
        ss.source_load(0.95, pilots)


def test_seed_option_by_hand() -> None:
    proj = {n: {"relative_half_width": 0.0, "relative_se_run": se}
            for n, se in zip(ss.CANDIDATE_N, (0.20, 0.12, 0.085, 0.06), strict=True)}
    opt = ss.seed_option(0.85, proj)
    rows = {(int(r["seeds"]), int(r["n"])): r["t_half_width"] for r in opt["table"]}
    assert rows[(6, 10000)] == pytest.approx(2.5705818356363146 * 0.085 / math.sqrt(6), rel=1e-9)
    assert rows[(8, 10000)] == pytest.approx(2.3646242510102993 * 0.085 / math.sqrt(8), rel=1e-9)
    # 6 x 10000 (0.0892) meets 10 % with 60 000; 8 x 5000 (0.1003) does not
    best = opt["r4_8b_rule_choice"]
    assert (best["seeds"], best["n"], best["total"]) == (6.0, 10000.0, 60000.0)


def test_rule_6_uncapped_case_is_unchanged() -> None:
    chosen = {0.20: 2000, 0.40: 5000, 0.60: 5000, 0.75: 10000, 0.85: 2000, 0.92: 10000}
    within = ss.allocate(chosen)  # 6 * 34 000 = 204 000 <= 220 000
    assert within["n_by_load"] == chosen
    assert within["total_completions"] == 204000 and within["flags"] == []
    assert within["r4_8b_applicable_at"] == [0.85, 0.92] and within["held_at_floor_tau_unstable"] == []


def test_rule_6_lowers_low_loads_first_and_keeps_0_85_and_0_92() -> None:
    # the researcher's example: 6 * 45 000 = 270 000 > cap; step (i) gives 6 * 33 000 = 198 000
    res = ss.allocate({0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 10000, 0.85: 10000, 0.92: 10000})
    assert res["n_by_load"] == {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 10000, 0.85: 10000, 0.92: 10000}  # sample-size record 2026-12-04 §4 B1
    assert res["total_completions"] == 6 * 33000 == 198000  # sample-size record 2026-12-04 §4 B1
    assert res["flags"] == ["CAP_RULE_6_APPLIED", "LOW_LOADS_LOWERED_TO_FLOOR"]
    assert res["r4_8b_applicable_at"] == [0.85, 0.92]
    # step (i) is enough: 0.75 keeps a value above its floor (6 * 33 000 = 198 000)
    keep = ss.allocate({0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 12000, 0.85: 8000, 0.92: 10000})
    assert keep["n_by_load"] == {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 12000, 0.85: 8000, 0.92: 10000}  # sample-size record 2026-12-04 §4 B1
    # 6 * 47 000 = 282 000 > cap; step (i) gives 6 * 35 000 = 210 000 <= cap: step (ii) not needed
    step1_only = ss.allocate({0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 12000, 0.85: 10000, 0.92: 10000})
    assert step1_only["n_by_load"] == {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 12000, 0.85: 10000,
                                       0.92: 10000}  # sample-size record 2026-12-04 §4 B1
    assert step1_only["flags"] == ["CAP_RULE_6_APPLIED", "LOW_LOADS_LOWERED_TO_FLOOR"]  # sample-size record 2026-12-04 §4 B1
    # step (ii) needed: 6 * 38 000 = 228 000 after (i), 6 * 28 000 = 168 000 after 0.75 goes to 5 000
    step2 = ss.allocate({0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 15000, 0.85: 10000, 0.92: 10000})
    assert step2["n_by_load"] == {**FLOORS, 0.85: 10000, 0.92: 10000}  # sample-size record 2026-12-04 §4 B1
    assert step2["flags"] == ["CAP_RULE_6_APPLIED", "LOW_LOADS_LOWERED_TO_FLOOR",
                              "TAIL_LOAD_BELOW_TOP_LOWERED_TO_FLOOR"]


def test_rule_6_splits_when_0_85_and_0_92_do_not_fit() -> None:
    # the 0.85 = 20 000 variant: 6 * 43 000 after (i), 6 * 38 000 after (ii),
    # R = (220 000 - 6 * 8 000) / 6 = 28 666, each gets floor(R / 2) = 14 333
    res = ss.allocate({0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 10000, 0.85: 20000, 0.92: 10000})
    assert res["n_by_load"] == {**FLOORS, 0.85: 14333, 0.92: 14333}  # sample-size record 2026-12-04 §4 B1
    assert res["total_completions"] == 6 * (8000 + 28666) == 219996  # sample-size record 2026-12-04 §4 B1
    assert res["r4_8b_applicable_at"] == []
    assert res["flags"] == ["CAP_RULE_6_APPLIED", "LOW_LOADS_LOWERED_TO_FLOOR",
                            "TAIL_LOAD_BELOW_TOP_LOWERED_TO_FLOOR",
                            "REMAINDER_SPLIT_BETWEEN_0_85_AND_0_92", "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE"]
    # every load at the largest candidate: always a result, 0.92 never below its tail floor
    worst = ss.allocate(dict.fromkeys(ss.E3_LOADS, 20000))
    assert worst["n_by_load"] == {**FLOORS, 0.85: 14333, 0.92: 14333}  # sample-size record 2026-12-04 §4 B1
    for case in (res, worst):
        assert case["total_completions"] <= 220000 and case["n_by_load"][0.92] >= 10000
    assert "TOP_LOAD_BELOW_TAIL_FLOOR" not in " ".join(res["flags"] + worst["flags"])


def test_compute_end_to_end_small() -> None:
    rng = random.Random(5)
    pilots = {0.75: [math.exp(0.4 * rng.gauss(0, 1)) for _ in range(5000)],
              0.92: [math.exp(0.4 * v) for v in _ar1(5000, 0.7, 6)]}
    body = ss.compute(pilots, draws=100)
    assert body["rules_record_sha256"] == ss.SIGNED_RECORD_SHA256
    assert set(body["per_load"]) == {"0.2", "0.4", "0.6", "0.75", "0.85", "0.92"}
    for key, floor in (("0.75", 5000), ("0.92", 10000), ("0.2", 1000)):  # sample-size record 2026-12-04 §4 B1
        assert body["per_load"][key]["choice"]["n"] >= floor
    assert body["per_load"]["0.6"]["r4_8b"] is None
    assert body["per_load"]["0.85"]["r4_8b"] is not None
    assert body["cap"]["total_completions"] <= ss.E3_TOTAL_CAP
    assert body["cap"]["remainder_unused"] == ss.E3_TOTAL_CAP - body["cap"]["total_completions"]
    assert body["sample_size_record"] == ss.SAMPLE_SIZE_RECORD


def _train_rows(*, per_mark_prompts: int = 200, c_levels: range = range(1, 17), per_level: int = 100) -> list[dict]:
    rows = []
    for mark in cg.MIX1_MARKS:
        cap = int(mark.split("x")[1])
        for c in c_levels:
            for i in range(per_level):
                rows.append({"split": "TRAIN", "mark": mark, "prompt_id": f"{mark}-{i % per_mark_prompts}",
                             "c_adm": c, "generation_mode": "NATURAL_EOS",
                             "output_tokens": cap if i % 2 else cap - 1, "output_max_tokens": cap})
    return rows


def test_coverage_gates_pass_and_each_failure() -> None:
    assert cg.coverage_report(_train_rows(per_level=200))["all_passed"] is True

    few = cg.distinct_prompts_gate(_train_rows(per_mark_prompts=199, per_level=200))
    assert few["passed"] is False and few["failing"] == list(cg.MIX1_MARKS)
    assert few["action"] == "limitation stated; no top-up possible"

    gap = cg.c_adm_gate(_train_rows(c_levels=range(1, 16), per_level=200))
    assert gap["failing"] == [16] and gap["passed"] is False
    thin = cg.c_adm_gate(_train_rows(per_level=24))  # 4 marks x 24 = 96 rows per level
    assert thin["failing"] == list(range(1, 17))

    rows = [{**r, "output_tokens": r["output_max_tokens"]} for r in _train_rows(per_level=200)]
    hz = cg.hazard_support_gate(rows)
    # by the signed uniform-cap amendment A1 (2026-11-25)
    assert hz["passed"] is False and hz["natural_stops"]["64x1024"] == 0

    cells = cg.slice_cell_gate({("4096", "TRAIN"): 258, ("4096", "SELECTION"): 63})
    assert cells["failing"] == ["4096|SELECTION"]

    with pytest.raises(FinalSplitLeakageError):
        cg.coverage_report([{**r, "split": "FINAL"} for r in _train_rows(per_level=1)])
    with pytest.raises(SplitIsolationError):
        cg.coverage_report([{**r, "split": "SELECTION"} for r in _train_rows(per_level=1)])


def test_mu_precision_gate_names_the_nearest_cl_level() -> None:
    k = 16
    passes = [True] * k
    for c in (3, 6, 10, 14):
        passes[c - 1] = False
    est = ServiceRateEstimate(
        k=k, completions=(0,) * k, time_s=(0.0,) * k, raw=(None,) * k, rel_se=(None,) * k,
        min_completions=(0,) * k, passes_precision=tuple(passes), isotonic=(None,) * k,
        isotonic_changed=False, used=(None,) * k, interpolated_levels=(), status="QUALIFIED",
        reason=None, capacity_rps=None, capacity_relative_gap=None, capacity_consistent=None, n_runs=1,
    )
    gate = cg.mu_precision_gate(est)
    assert gate["failing"] == [3, 6, 10, 14]
    # 3 is between 2 and 4 (tie -> 4); 6 between 4 and 8 (tie -> 8); 10 between 8 and 12 (tie -> 12)
    assert gate["top_up_cl_mix1_k"] == {3: 4, 6: 8, 10: 12, 14: 16}


def test_rule_7_eight_seeds_fit_only_after_rule_6_lowers_the_low_loads() -> None:
    chosen = {0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 10000, 0.85: 20000, 0.92: 20000}
    pairs = {0.85: (8, 5000), 0.92: (8, 10000)}
    # before rule 6: 6 * 25 000 + 8 * 15 000 = 270 000 > 220 000; after step (i): 198 000
    res = ss.allocate(chosen, seed_choices=pairs)
    assert res["n_by_load"] == {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 10000, 0.85: 5000, 0.92: 10000}  # sample-size record 2026-12-04 §4 B1
    assert res["seeds_by_load"] == {0.20: 6, 0.40: 6, 0.60: 6, 0.75: 6, 0.85: 8, 0.92: 8}
    assert res["total_completions"] == 6 * 13000 + 8 * 15000 == 198000  # sample-size record 2026-12-04 §4 B1
    assert res["flags"] == ["CAP_RULE_6_APPLIED", "LOW_LOADS_LOWERED_TO_FLOOR"]
    assert res["r4_8b_applicable_at"] == [0.85, 0.92]
    # the seed count decides: low loads at 3 000 fit with six seeds (6 * 34 000 = 204 000) but not
    # with eight (6 * 19 000 + 8 * 15 000 = 234 000), where rule 6 lowers them and eight seeds stay
    mild = {0.20: 3000, 0.40: 3000, 0.60: 3000, 0.75: 10000, 0.85: 20000, 0.92: 20000}
    six = ss.allocate(mild, seed_choices={0.85: (6, 5000), 0.92: (6, 10000)})
    assert six["flags"] == [] and six["n_by_load"][0.20] == 3000 and six["total_completions"] == 204000
    eight = ss.allocate(mild, seed_choices=pairs)
    assert eight["flags"] == ["CAP_RULE_6_APPLIED", "LOW_LOADS_LOWERED_TO_FLOOR"]
    assert eight["n_by_load"][0.20] == 1000 and eight["seeds_by_load"][0.92] == 8  # sample-size record 2026-12-04 §4 B1
    assert eight["total_completions"] == 6 * 13000 + 8 * 15000 == 198000  # sample-size record 2026-12-04 §4 B1


def test_rule_7_pairs_replace_r4_8_and_count_actual_seeds_without_the_cap() -> None:
    chosen = {**FLOORS, 0.85: 10000, 0.92: 20000}
    res = ss.allocate(chosen, seed_choices={0.85: (8, 2000), 0.92: (6, 10000)})
    assert res["n_by_load"] == {**FLOORS, 0.85: 2000, 0.92: 10000}
    assert res["seeds_by_load"][0.85] == 8 and res["seeds_by_load"][0.92] == 6
    assert res["total_completions"] == 6 * 8000 + 8 * 2000 + 6 * 10000 == 124000  # sample-size record 2026-12-04 §4 B1
    assert res["flags"] == []


def test_rule_7_a_split_returns_both_loads_to_six_seeds() -> None:
    chosen = dict.fromkeys(ss.E3_LOADS, 20000)
    res = ss.allocate(chosen, seed_choices={0.85: (8, 20000), 0.92: (8, 20000)})
    assert res["n_by_load"] == {**FLOORS, 0.85: 14333, 0.92: 14333}  # sample-size record 2026-12-04 §4 B1
    assert res["seeds_by_load"] == dict.fromkeys(ss.E3_LOADS, 6)
    assert res["total_completions"] <= 220000 and res["r4_8b_applicable_at"] == []
    # a flagged pilot 0.92 takes B2 (8 x 10 333): the R4.8b pair is not used
    flagged = ss.allocate({**FLOORS, 0.85: 20000, 0.92: 20000}, unstable_pilot_loads=[0.92],
                          seed_choices={0.85: (8, 5000), 0.92: (8, 10000)})
    assert flagged["n_by_load"] == {**FLOORS, 0.85: 10333, 0.92: 10333}  # sample-size record 2026-12-04 §4 B2
    assert flagged["seeds_by_load"] == {**dict.fromkeys(ss.E3_LOADS, 6), 0.85: 8, 0.92: 8}  # sample-size record 2026-12-04 §4 B2
    for bad in ({0.75: (8, 10000)}, {0.85: (7, 5000)}, {0.92: (8, 5000)}):
        with pytest.raises(ValueError, match="R4.8b pair"):
            ss.allocate(dict(FLOORS), seed_choices=bad)


def test_machine_readable_e3_record_matches_the_contract_schema(tmp_path: Path) -> None:
    import hashlib
    import json

    from paper1 import nvidia_contract as nc

    res = ss.allocate({0.20: 5000, 0.40: 5000, 0.60: 5000, 0.75: 10000, 0.85: 20000, 0.92: 20000},
                      seed_choices={0.85: (8, 5000), 0.92: (8, 10000)})
    record = ss.final_e3_sizes_record(res)
    assert ss.E3_FINAL_SIZES_SCHEMA == nc.E3_FINAL_SIZES_SCHEMA == record["schema"]
    assert set(record["n_by_cell"]) == set(record["seeds_by_cell"]) == set(nc.V4_E3_FLOORS)
    assert record["n_by_cell"] == {"RHO020": 1000, "RHO040": 1000, "RHO060": 1000, "RHO075": 10000,  # sample-size record 2026-12-04 §4 B1
                                   "RHO085": 5000, "RHO092": 10000}
    assert record["seeds_by_cell"] == {"RHO020": 6, "RHO040": 6, "RHO060": 6, "RHO075": 6, "RHO085": 8, "RHO092": 8}
    assert all(record["n_by_cell"][c] >= nc.V4_E3_FLOORS[c] for c in nc.V4_E3_FLOORS)
    path = tmp_path / "e3-final-sizes.json"
    digest = ss.write_final_e3_sizes_record({"final_e3_sizes": record}, path)
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    n_by_cell, seeds_by_cell = nc.load_signed_e3_sizes(path, digest)  # the contract reads it back
    assert (n_by_cell, seeds_by_cell) == (record["n_by_cell"], record["seeds_by_cell"])
    assert json.loads(path.read_text(encoding="utf-8"))["cap"] == 220000


RECORD_N = {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 5000, 0.85: 10333, 0.92: 10333}
RECORD_SEEDS = {0.20: 6, 0.40: 6, 0.60: 6, 0.75: 6, 0.85: 8, 0.92: 8}


def test_b1_floors_by_load() -> None:
    # sample-size record 2026-12-04 §4 B1
    assert {x: ss.floor_for(x) for x in ss.E3_LOADS} == {0.20: 1000, 0.40: 1000, 0.60: 1000,
                                                         0.75: 5000, 0.85: 2000, 0.92: 10000}
    assert ss.TAIL_LOADS == (0.92,)
    with pytest.raises(ValueError):
        ss.floor_for(0.5)


def test_b2_any_r4_8_choice_gives_the_signed_table() -> None:
    # sample-size record 2026-12-04 §4 B2: TAU_UNSTABLE at 0.92 -> 8 x 10 333; remainder unused
    import itertools
    low = (2000, 5000, 10000, 20000)
    for a, b, c, d in itertools.product(low, low, low, (5000, 10000, 20000)):
        res = ss.allocate({0.20: a, 0.40: b, 0.60: c, 0.75: d, 0.85: 20000, 0.92: 20000},
                          unstable_pilot_loads=[0.92])
        assert res["n_by_load"] == RECORD_N and res["seeds_by_load"] == RECORD_SEEDS
        assert res["total_completions"] == 213328 and res["remainder_unused"] == 6672
        assert res["flags"][0] == "TAU_UNSTABLE_AT_TOP_LOAD"
        assert res["flags"][-1] == "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE"
        assert "REMAINDER_SPLIT_BETWEEN_0_85_AND_0_92" not in res["flags"]
        assert res["r4_8b_applicable_at"] == []
    assert res["seed_ids_by_load"][0.92] == (11, 29, 47, 83, 89, 97, 103, 107)
    assert res["seed_ids_by_load"][0.20] == (11, 29, 47, 83, 89, 97)
    paired = ss.allocate(dict(ss.FLOORS_BY_LOAD), unstable_pilot_loads=[0.92],
                         seed_choices={0.85: (6, 5000), 0.92: (6, 10000)})
    assert paired["n_by_load"] == RECORD_N and paired["seeds_by_load"] == RECORD_SEEDS


def test_signed_e3_record_round_trips_through_the_contract(tmp_path: Path) -> None:
    from paper1 import nvidia_contract as nc
    rec = ss.final_e3_sizes_record(ss.allocate(dict(ss.FLOORS_BY_LOAD), unstable_pilot_loads=[0.92]))
    assert rec == {"schema": "p1-e3-final-sizes-v1",
                   "n_by_cell": {"RHO020": 1000, "RHO040": 1000, "RHO060": 1000, "RHO075": 5000,
                                 "RHO085": 10333, "RHO092": 10333},
                   "seeds_by_cell": {"RHO020": 6, "RHO040": 6, "RHO060": 6, "RHO075": 6,
                                     "RHO085": 8, "RHO092": 8},
                   "total_completions": 213328, "cap": 220000}
    path = tmp_path / "e3-final-sizes.json"
    digest = ss.write_final_e3_sizes_record({"final_e3_sizes": rec}, path)
    assert nc.load_signed_e3_sizes(path, digest) == (rec["n_by_cell"], rec["seeds_by_cell"])
    assert all(rec["n_by_cell"][c] >= nc.V4_E3_FLOORS[c] for c in nc.V4_E3_FLOORS)  # needs dependency (b)


def test_sample_size_record_pin_and_declarations(tmp_path: Path) -> None:
    assert ss.check_sample_size_record(ROOT / ss.SAMPLE_SIZE_RECORD) == ss.SAMPLE_SIZE_RECORD_SHA256
    (tmp_path / "r.md").write_text("edited", encoding="utf-8")
    with pytest.raises(ValueError, match="is not the signed sample-size record"):
        ss.check_sample_size_record(tmp_path / "r.md")
    assert [d["id"] for d in ss.DECLARATIONS_BEFORE_FINAL] == [
        "TAU_UNSTABLE_AT_TOP_LOAD", "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE",
        "H2_AT_0_85_MAY_BE_REJECTED_FOR_PRECISION", "WINDOWED_MEAN_WAIT_FIGURE_AT_0_92"]
