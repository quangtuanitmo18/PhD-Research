"""v4 S2: per-seed t interval as the primary FINAL interval (DR-5 section 3, signed 2026-11-14).

Kept in its own file: tests/analysis/test_uncertainty.py is a digest-protected T10 file.
"""

from __future__ import annotations

import math

import pytest

from analysis.main.uncertainty import UncertaintyPolicy, classify_interval


def _v4_reference_rows(name: str) -> list[dict[str, object]]:
    import json
    from pathlib import Path

    table = json.loads(
        (Path(__file__).resolve().parent / "fixtures" / "v4_reference" / name).read_bytes()
    )
    return [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]


def test_v4_student_t_quantile_matches_the_signed_reference_values() -> None:
    from analysis.main.uncertainty import student_t_quantile

    # DR-5 R5.3 and spec S2 acceptance values (SciPy stats.t.ppf while drafting).
    expected = {
        1: 12.706204736174694,
        2: 4.302652729749462,
        4: 2.7764451051977934,
        5: 2.5705818356363146,
    }
    for df, value in expected.items():
        assert abs(student_t_quantile(0.975, df) - value) < 1e-9
        assert abs(student_t_quantile(0.025, df) + value) < 1e-9
    assert student_t_quantile(0.5, 5) == 0.0
    # Large df approaches the normal quantile.
    assert abs(student_t_quantile(0.975, 100000) - 1.959990) < 1e-4
    for bad_p in (0.0, 1.0, -0.1, float("nan"), True):
        with pytest.raises(ValueError):
            student_t_quantile(bad_p, 5)
    for bad_df in (0, -1, 2.5, True):
        with pytest.raises(ValueError):
            student_t_quantile(0.975, bad_df)


def test_v4_per_seed_t_interval_by_hand() -> None:
    from analysis.main.uncertainty import per_seed_t_interval, student_t_quantile

    # Symmetric errors: the interval is centred at 0.
    sym = per_seed_t_interval({"a": -0.02, "b": 0.02, "c": -0.01, "d": 0.01, "e": -0.03, "f": 0.03})
    assert sym.point == pytest.approx(0.0, abs=1e-18)
    assert sym.lower == pytest.approx(-sym.upper, abs=1e-18)
    assert sym.n_clusters == 6 and sym.n_usable == 6 and sym.flags == ()

    # q = 3: mean 0.02, s = 0.01, half-width = t_{0.975; 2} * 0.01 / sqrt(3).
    three = per_seed_t_interval({"r1": 0.01, "r2": 0.02, "r3": 0.03}, final_cell=True)
    half = student_t_quantile(0.975, 2) * 0.01 / math.sqrt(3)
    assert three.point == pytest.approx(0.02, abs=1e-15)
    assert three.lower == pytest.approx(0.02 - half, abs=1e-12)
    assert three.upper == pytest.approx(0.02 + half, abs=1e-12)
    assert three.flags == ("FEWER_THAN_SIX_RUNS",)
    # The flag is not blocking: a narrow interval inside the tolerance still passes.
    label, _ = classify_interval(three, lower_bound=-0.10, upper_bound=0.10)
    assert label == "PASS"
    # Outside FINAL the flag is not raised.
    assert per_seed_t_interval({"r1": 0.01, "r2": 0.02, "r3": 0.03}).flags == ()

    # q = 2: no bounds, INSUFFICIENT_CLUSTERS, hence INCONCLUSIVE.
    two = per_seed_t_interval({"r1": 0.01, "r2": 0.02}, final_cell=True)
    assert two.point == pytest.approx(0.015, abs=1e-15)
    assert two.lower is None and two.upper is None
    assert two.flags == ("INSUFFICIENT_CLUSTERS", "FEWER_THAN_SIX_RUNS")
    assert classify_interval(two, lower_bound=-0.10, upper_bound=0.10)[0] == "INCONCLUSIVE"

    # Identical errors: zero width is reported as degenerate (D6-A2 then applies).
    flat = per_seed_t_interval({f"r{i}": 0.5 for i in range(6)})
    assert flat.degenerate and "DEGENERATE_UNCERTAINTY" in flat.flags
    assert classify_interval(flat, lower_bound=-0.10, upper_bound=0.10)[0] == "FAIL"
    inside = per_seed_t_interval({f"r{i}": 0.01 for i in range(6)})
    assert classify_interval(inside, lower_bound=-0.10, upper_bound=0.10)[0] == "INCONCLUSIVE"

    # The result does not depend on the order of the mapping.
    forward = {"a": 0.03, "b": -0.01, "c": 0.02, "d": 0.00, "e": 0.01, "f": 0.04}
    backward = dict(reversed(list(forward.items())))
    assert per_seed_t_interval(forward) == per_seed_t_interval(backward)

    for bad in ({"a": float("nan"), "b": 0.0, "c": 0.0}, {"": 0.0, "b": 0.0, "c": 0.0}, [0.1, 0.2]):
        with pytest.raises(ValueError):
            per_seed_t_interval(bad)  # type: ignore[arg-type]


def test_v4_per_seed_t_interval_matches_every_reference_interval_and_verdict() -> None:
    from analysis.main.uncertainty import per_seed_t_interval

    errors: dict[tuple[object, ...], dict[str, float]] = {}
    for row in _v4_reference_rows("runs_errors.json"):
        key = (row["world"], row["model"], row["rho_nom"], row["metric"])
        errors.setdefault(key, {})[f"seed-{row['seed']}"] = float(row["error"])  # type: ignore[arg-type]
    verdicts = _v4_reference_rows("verdicts.json")
    assert len(verdicts) == 336
    for row in verdicts:
        key = (row["world"], row["model"], row["rho_nom"], row["metric"])
        summary = per_seed_t_interval(errors[key], final_cell=True)
        assert summary.n_clusters == 6 and summary.flags == ()
        assert summary.point == pytest.approx(row["e_bar"], abs=1e-12)
        assert summary.lower == pytest.approx(row["ci_lo"], abs=1e-12)
        assert summary.upper == pytest.approx(row["ci_hi"], abs=1e-12)
        tol = float(row["tol"])  # type: ignore[arg-type]
        label, _ = classify_interval(summary, lower_bound=-tol, upper_bound=tol)
        assert label == row["verdict"], key


def test_v4_policy_declares_the_primary_interval_and_refuses_older_payloads() -> None:
    from analysis.main.uncertainty import (
        DEFAULT_MIN_CLUSTERS_FOR_DECISION,
        PRIMARY_INTERVAL_PER_SEED_T,
    )

    assert DEFAULT_MIN_CLUSTERS_FOR_DECISION == 3
    payload = UncertaintyPolicy.default().to_payload()
    assert payload["primary_interval"] == PRIMARY_INTERVAL_PER_SEED_T == "PER_SEED_T"
    assert UncertaintyPolicy.from_payload(payload).to_payload() == payload

    older = {k: v for k, v in payload.items() if k != "primary_interval"}
    with pytest.raises(ValueError, match="no primary_interval"):
        UncertaintyPolicy.from_payload(older)
    with pytest.raises(ValueError, match="primary_interval must equal"):
        UncertaintyPolicy.from_payload({**payload, "primary_interval": "HIERARCHICAL_BOOTSTRAP"})
    with pytest.raises(ValueError, match="primary_interval must equal"):
        UncertaintyPolicy(primary_interval="BOOTSTRAP")
