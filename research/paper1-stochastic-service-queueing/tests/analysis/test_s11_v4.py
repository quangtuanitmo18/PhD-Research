"""Plan D Task 15 (comparators) and Task 16 additions (planning probabilities), batch plan A8.

The world runner ``run_world`` (Task 15) drives the production chain through the v4 tree writer of
Plan D Task 14, which does not exist yet; it is not built here and not tested.
"""

from __future__ import annotations

import math

import pytest

from analysis.rehearsal import s11_v4 as s11

# --- Task 15: near-threshold rule, reference comparison, mu check, A3 -----------------------------


def test_mc_se_by_hand() -> None:
    # relative metrics: sqrt(sum (mcse_r / measured_r)^2) / q
    runs = [(0.02, 2.0), (0.04, 4.0), (0.03, 1.5)]
    want = math.sqrt(0.01 ** 2 + 0.01 ** 2 + 0.02 ** 2) / 3
    assert s11.mc_se(runs, metric="p99") == pytest.approx(want)
    # P_d0 is absolute: sqrt(sum mcse_r^2) / q
    assert s11.mc_se(runs, metric="P_d0") == pytest.approx(math.sqrt(0.02 ** 2 + 0.04 ** 2 + 0.03 ** 2) / 3)


def test_near_threshold_rule_by_hand() -> None:
    # ci_hi 0.095 is 0.005 from +tol 0.10; 2 MC SE = 0.006 -> near
    assert s11.is_near_threshold(ci_lo=0.02, ci_hi=0.095, tol=0.10, mc_se=0.003)
    # 2 MC SE = 0.004 < 0.005 -> not near
    assert not s11.is_near_threshold(ci_lo=0.02, ci_hi=0.095, tol=0.10, mc_se=0.002)
    # the lower bound -tol counts too
    assert s11.is_near_threshold(ci_lo=-0.199, ci_hi=0.0, tol=0.20, mc_se=0.001)


def _ref(rows: list[list]) -> dict:
    return {"columns": ["world", "model", "rho_nom", "metric", "e_bar", "ci_lo", "ci_hi", "tol", "verdict"],
            "rows": rows}


def test_compare_reference_equal_near_and_mismatch() -> None:
    ref = _ref([
        ["W2", "M3-online", 0.4, "mean", 0.0, -0.02, 0.02, 0.10, "PASS"],      # equal
        ["W2", "M3-online", 0.4, "p95", 0.09, 0.07, 0.098, 0.15, "PASS"],      # far from tol: must be equal
        ["W2", "M3-online", 0.75, "p99", 0.0, -0.05, 0.195, 0.20, "PASS"],     # near threshold
        ["W2", "L1(mu true)", 0.4, "mean", 0.0, -0.01, 0.01, 0.10, "PASS"],    # not compared
    ])
    got = {("M3-online", 0.4, "mean"): "PASS", ("M3-online", 0.4, "p95"): "FAIL",
           ("M3-online", 0.75, "p99"): "INCONCLUSIVE"}
    mcse = {("M3-online", 0.75, "p99"): 0.004}
    out = s11.compare_reference(got, "W2", reference=ref, mc_se_by_cell=mcse)
    by = {(c["model"], c["rho_nom"], c["metric"]): c["status"] for c in out["cells"]}
    assert by[("M3-online", 0.4, "mean")] == s11.EQUAL
    assert by[("M3-online", 0.4, "p95")] == s11.MISMATCH
    assert by[("M3-online", 0.75, "p99")] == s11.NEAR_THRESHOLD_ACCEPTED
    assert ("L1(mu true)", 0.4, "mean") not in by
    assert out["not_compared"] == [{"model": "L1(mu true)", "rho_nom": 0.4, "metric": "mean"}]
    assert out["accepted"] is False


def test_key_cell_near_threshold_is_reported_not_accepted() -> None:
    ref = _ref([["W1", "L1", 0.92, "p99", 0.1, 0.0, 0.199, 0.20, "PASS"]])
    out = s11.compare_reference({("L1", 0.92, "p99"): "PASS"}, "W1", reference=ref,
                                mc_se_by_cell={("L1", 0.92, "p99"): 0.01})
    (cell,) = out["cells"]
    assert cell["key_cell"] and cell["status"] == s11.REPORT_TO_RESEARCHER
    assert out["accepted"] is False and out["report_to_researcher"] == [cell]


def test_key_cell_must_be_equal_and_h4_cells_are_key() -> None:
    assert s11.is_key_cell("W3", "L1", 0.92, "p99")
    assert s11.is_key_cell("W1", "L1-const", 0.60, "mean")
    assert not s11.is_key_cell("W1", "L1", 0.85, "mean")
    ref = _ref([["W1", "L1", 0.4, "mean", 0.0, -0.01, 0.01, 0.10, "PASS"]])
    out = s11.compare_reference({("L1", 0.4, "mean"): "INCONCLUSIVE"}, "W1", reference=ref, mc_se_by_cell={})
    assert out["cells"][0]["status"] == s11.MISMATCH


def test_missing_reported_cell_is_a_mismatch() -> None:
    ref = _ref([["W1", "L1", 0.4, "mean", 0.0, -0.01, 0.01, 0.10, "PASS"]])
    out = s11.compare_reference({}, "W1", reference=ref, mc_se_by_cell={})
    assert out["cells"][0]["status"] == s11.MISMATCH and out["cells"][0]["got"] is None


def test_compare_reference_reads_the_fixture() -> None:
    ref = s11.load_reference_verdicts()
    rows = [r for r in ref["rows"] if r[0] == "W1" and r[1] != "L1(mu true)"]
    got = {(r[1], r[2], r[3]): r[8] for r in rows}
    out = s11.compare_reference(got, "W1", mc_se_by_cell={})
    assert out["accepted"] is True and all(c["status"] == s11.EQUAL for c in out["cells"])


def test_mu_check() -> None:
    mu = tuple(float(c) for c in range(1, 17))
    est = {c: (mu[c - 1] * 1.01, 0.05 * mu[c - 1]) for c in range(1, 17)}
    out = s11.mu_check(est, mu)
    assert out["status"] == "PASS"
    est[12] = (12 * 1.04, 1.0)  # within 3 SE but 4 % off at a CL level
    out = s11.mu_check(est, mu)
    assert out["status"] == "FAIL" and out["failing"] == [12]
    est[12] = (12.0, 0.1)
    est[3] = (3.0 * 1.5, 0.1)  # not a CL level: only the 3 SE rule applies, and it fails
    assert s11.mu_check(est, mu)["failing"] == [3]


def _fake_report(cells: dict) -> dict:
    return {"cells": cells}


def test_a3_uses_hw8_at_085_092_and_flags_ratio_above_15() -> None:
    planning = {"cells": {"0.92:10333": {"L1:p99": {"hw6": 0.245, "hw8": 0.195}}}}
    rep = _fake_report({"E3:0.92": {"L1": {"p99": (0.10, 0.10 + 2 * 0.30)}}})  # hw 0.30 > 1.5 * 0.195
    out = s11.a3_compare(rep, planning)
    assert out["status"] == "STOP"
    (row,) = out["rows"]
    assert row["planning_hw"] == 0.195 and row["ratio"] == pytest.approx(0.30 / 0.195)


def test_a3_hw6_elsewhere_h2_and_not_gated() -> None:
    planning = {"cells": {
        "0.40:1000": {"L1:mean": {"hw6": 0.02, "hw8": 0.017}, "H2:p99": {"hw6": 0.1, "hw8": 0.08}},
        "0.92:10333": {"M3-online:deadline": {"hw6": 0.01, "hw8": 0.008}},
    }}
    rep = _fake_report({
        "E3:0.40": {"L1": {"mean": (0.0, 0.04)}, "L1-const": {"mean": (0.0, 1.0)}, "H2": {"p99": (-0.05, 0.05)}},
        "E3:0.92": {"M3-online": {"P_d0": (0.0, 0.016)}},
    })
    out = s11.a3_compare(rep, planning)
    assert out["status"] == "PASS"
    rows = {(r["cell"], r["key"]): r for r in out["rows"]}
    assert rows[("0.40:1000", "L1:mean")]["planning_hw"] == 0.02
    assert rows[("0.40:1000", "H2:p99")]["ratio"] == pytest.approx(0.5)
    assert rows[("0.92:10333", "M3-online:deadline")]["planning_hw"] == 0.008
    assert {"cell": "0.40:1000", "key": "L1-const:mean"} in out["not_gated"]


def test_a3_lists_cells_absent_from_planning() -> None:
    out = s11.a3_compare(_fake_report({"E3:0.60": {"L1": {"mean": (0.0, 0.1)}}}), {"cells": {}})
    assert out["status"] == "PASS" and out["rows"] == []
    assert out["not_gated"] == [{"cell": "0.60:1000", "key": "L1:mean"}]
