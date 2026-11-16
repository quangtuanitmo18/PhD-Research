"""Per-run measurement checks of campaign v4 (DR-4 section 4; S8): one passing and one failing
synthetic run per check, and the pilot's sampler pair."""

from __future__ import annotations

import random

import pytest

from analysis.preregistered import measurement_checks_v4 as mc


def _row(w, s, t, status="COMPLETED"):
    return {"request_status": status, "w_ms": w, "s_ms": s, "t_ms": t}


def test_m1_identity_within_one_microsecond() -> None:
    good = [_row(10.0, 20.0, 30.0), _row(0.0, 5.0, 5.0009), _row(1.0, 1.0, 9.0, status="TIMEOUT")]
    report = mc.m1_identity(good)
    assert report["status"] == "PASS" and report["completed_rows"] == 2 and report["violations"] == 0
    # W + S - T = 2 microseconds on one row fails the run (the spec's acceptance case)
    bad = mc.m1_identity([_row(10.0, 20.0, 30.0), _row(10.0, 20.0, 29.998)])
    assert bad["status"] == "FAIL" and bad["violations"] == 1
    assert bad["max_abs_gap_ms"] == pytest.approx(0.002)
    assert bad["consequence"].startswith("run not usable")
    assert mc.m1_identity([_row(10.0, None, 30.0)])["status"] == "FAIL"
    assert mc.m1_identity([])["status"] == "FAIL"


def test_m2_preemptions_reported_and_flagged_above_a_tenth_of_a_percent() -> None:
    assert mc.m2_preemptions(0, 2200)["status"] == "REPORTED"
    assert mc.m2_preemptions(2, 2200)["status"] == "REPORTED"  # 0.09 %
    flagged = mc.m2_preemptions(3, 2200)  # 0.136 %
    assert flagged["status"] == "FLAGGED" and flagged["share"] == pytest.approx(3 / 2200)
    with pytest.raises(ValueError):
        mc.m2_preemptions(1, 0)


def test_m3_kv_peak_states() -> None:
    samples = [{"kv_cache_usage_perc": v} for v in (0.1, 0.62, 0.4)] + [{"error": "OSError"}]
    full = mc.m3_kv_peak(samples, run_seconds=3.0)
    assert full["status"] == "REPORTED" and full["peak_kv_cache_usage_perc"] == 0.62
    assert full["samples"] == 3 and full["failed_scrapes"] == 1
    thin = mc.m3_kv_peak(samples, run_seconds=100.0)
    assert thin["status"] == "INCOMPLETE" and thin["peak_kv_cache_usage_perc"] == 0.62
    assert mc.m3_kv_peak(None, 10.0)["status"] == "MISSING"
    assert mc.m3_kv_peak(None, 10.0, sampler_off=True)["status"] == "OFF"


def test_m4_generator_lag_p99_below_five_milliseconds() -> None:
    planned = [i * 0.1 for i in range(1000)]
    on_time = [p + 0.0005 for p in planned]
    lags = mc.generator_lags_ms(planned, on_time)
    good = mc.m4_generator_lag(lags)
    assert good["status"] == "PASS" and good["p99_lag_ms"] == pytest.approx(0.5)
    late = list(on_time)
    for i in range(980, 1000):  # 2 % of the requests are 8 ms late
        late[i] = planned[i] + 0.008
    bad = mc.m4_generator_lag(mc.generator_lags_ms(planned, late))
    assert bad["status"] == "FAIL" and bad["p99_lag_ms"] == pytest.approx(8.0)
    with pytest.raises(ValueError):
        mc.generator_lags_ms([0.0], [0.0, 1.0])


def test_m5_drain_evidence() -> None:
    assert mc.m5_drain({"drained": True, "running": 0, "waiting": 0})["status"] == "PASS"
    for evidence in (None, {"drained": False, "running": 0, "waiting": 0},
                     {"drained": True, "running": 1, "waiting": 0}, {"drained": True}):
        report = mc.m5_drain(evidence)
        assert report["status"] == "FAIL" and report["consequence"] == "UNSUPPORTED_INITIAL_CONDITION"


def test_m7_and_m9_reports() -> None:
    assert mc.m7_cap_fallback(3, 2000) == {
        "check": "M7", "status": "REPORTED", "cap_fallback_count": 3, "completed": 2000,
        "share": 3 / 2000,
    }
    rows = [{"request_status": "COMPLETED"}] * 990 + [{"request_status": "TIMEOUT"}] * 10
    assert mc.m9_unresolved(rows)["status"] == "REPORTED"  # exactly 1 %: not above
    over = mc.m9_unresolved(rows + [{"request_status": "ERROR"}])
    assert over["status"] == "FLAGGED" and over["p99_is_lower_bound"] is True


def test_m8_n_repeatability_is_reported_per_mark() -> None:
    subset = {64: ["a", "b", "c"], 4096: ["x", "y"]}

    def rows(n_by_prompt, mark):
        return [{"prompt_id": p, "l_bin": mark, "output_tokens_actual": n} for p, n in n_by_prompt]

    runs = {
        "run-1": rows([("a", 10), ("b", 20), ("c", 30), ("a", 99)], 64) + rows([("x", 400), ("y", 100)], 4096),
        "run-2": rows([("a", 10), ("b", 20), ("zz", 5)], 64) + rows([("x", 380), ("y", 100)], 4096),
    }
    report = mc.m8_n_repeatability(runs, subset)
    low, high = report["per_mark"]["64"], report["per_mark"]["4096"]
    assert report["status"] == "REPORTED"
    # only the first occurrence in a run counts ("a" again with 99 is ignored); "c" is in one run
    assert low["prompts_served_by_two_or_more_runs"] == 2 and low["share_identical_n"] == 1.0
    assert high["prompts_served_by_two_or_more_runs"] == 2 and high["identical_n"] == 1
    assert high["share_identical_n"] == 0.5 and high["range_n_max"] == 20


def _lags(seed: int, n: int = 1100, shift_tail: float = 0.0) -> list[float]:
    rng = random.Random(seed)
    lags = [abs(rng.gauss(0.3, 0.1)) for _ in range(n)]
    for i in range(0, n, 20):  # the slowest 5 % of the requests
        lags[i] += 2.0 + shift_tail
    return lags


def test_sampler_pair_three_verdicts() -> None:
    off = _lags(1)
    same = mc.sampler_pair(list(off), off, seed_label="pair")
    assert same["status"] == "PASS" and same["difference_ms"] == 0.0
    small = mc.sampler_pair(_lags(1, shift_tail=0.2), off, seed_label="pair")
    assert small["status"] == "PASS" and small["interval_95_ms"][1] <= 1.0
    large = mc.sampler_pair(_lags(1, shift_tail=4.0), off, seed_label="pair")
    assert large["status"] == "FAIL" and large["interval_95_ms"][0] > 1.0
    # a tail shift that varies between requests (0 to 1.6 ms): the interval straddles 1 ms
    rng = random.Random(7)
    varying = [v + (rng.uniform(0.0, 1.6) if i % 20 == 0 else 0.0) for i, v in enumerate(off)]
    near = mc.sampler_pair(varying, off, seed_label="pair")
    assert near["status"] == "INCONCLUSIVE"
    assert near["interval_95_ms"][0] <= 1.0 < near["interval_95_ms"][1]
    assert near["consequence"] == "reported; the sampler stays on"
    # a constant 1.0 ms shift of the tail is exactly at the limit: upper bound 1.0, PASS
    assert mc.sampler_pair(_lags(1, shift_tail=1.0), off, seed_label="pair")["status"] == "PASS"
    # deterministic: the bootstrap is seeded from the label
    assert mc.sampler_pair(_lags(1, shift_tail=1.0), off, seed_label="pair") == mc.sampler_pair(
        _lags(1, shift_tail=1.0), off, seed_label="pair"
    )
    with pytest.raises(ValueError):
        mc.sampler_pair([1.0], [1.0, 2.0], seed_label="x")


def test_run_report_marks_a_run_unusable_on_m1_or_m5() -> None:
    good = mc.run_report("r", [mc.m1_identity([_row(1.0, 2.0, 3.0)]),
                               mc.m5_drain({"drained": True, "running": 0, "waiting": 0}),
                               mc.m2_preemptions(5, 100)])
    assert good["usable"] is True and good["checks"]["M2"]["status"] == "FLAGGED"
    bad = mc.run_report("r", [mc.m1_identity([_row(1.0, 2.0, 3.5)]), mc.m5_drain(None)])
    assert bad["usable"] is False and bad["blocking_checks"] == ["M1", "M5"]


def test_quantile_is_an_observed_value() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert mc.quantile_higher(values, 0.5) == 2.0
    assert mc.quantile_higher(values, 0.99) == 4.0
    assert mc.quantile_higher(list(range(1, 1101)), 0.99) == 1089.0
