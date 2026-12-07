"""Signed B1 completion floors in the analysis policy, keyed to the v4 contract.

Category A, reviewer ruling 2026-12-07 record 1 §12 item 6 (released). Source: signed sample-size
record 2026-12-04 §4 B1 (option (a)) and its §9 pins: the ordinary per-run floor is 1 000 at E3 0.20,
0.40 and 0.60 and stays 2 000 elsewhere; E3:0.75 leaves the tail cells with a floor of 5 000; the
tail cells are E3:0.92 (10 000) and E4. Earlier campaigns keep the frozen policy unchanged.
"""

from __future__ import annotations

import pytest

from analysis.main import evaluation_v4 as ev
from analysis.main import uncertainty as unc
from analysis.main.uncertainty import UncertaintyPolicy

V4 = unc.V4_CAMPAIGN_CONTRACT


@pytest.mark.parametrize(("cell", "floor"), [
    ("E3:0.20", 1000), ("E3:0.40", 1000), ("E3:0.60", 1000), ("E3:0.75", 5000),
    ("E3:0.85", 2000), ("E3:0.92", 10000), ("E4", 10000), ("E5:0.40", 2000), ("E5:0.85", 2000),
    ("E6:0.75", 2000),
])
def test_v4_floors_follow_the_signed_b1_table(cell: str, floor: int) -> None:
    assert unc.v4_completion_floor(cell) == floor
    assert ev.p99_completion_floor(cell, campaign_contract=V4) == floor


def test_v4_tail_cells_drop_e3_075() -> None:
    assert unc.V4_TAIL_CELLS == ("E3:0.92", "E4")
    assert unc.v4_is_tail_cell("E3:0.92") and not unc.v4_is_tail_cell("E3:0.75")


def test_earlier_campaigns_keep_the_frozen_policy() -> None:
    assert ev.p99_completion_floor("E3:0.75") == ev.p99_completion_floor("E3:0.92") == 10000
    assert ev.p99_completion_floor("E3:0.20") == 2000
    pol = UncertaintyPolicy.default()
    assert tuple(pol.tail["tail_cells"]) == ("E3:0.75", "E3:0.92", "E4")
    assert pol.ordinary_min_completions == 2000 and pol.tail["min_completions_per_run"] == 10000
    with pytest.raises(ValueError, match="campaign_contract"):
        ev.p99_completion_floor("E3:0.20", campaign_contract="nvidia-campaign-v3")


def _runs(n_runs: int, n_per_run: int):
    return [unc.build_run_blocks(f"r{r}", ("E3", "0.20"), list(range(n_per_run)), block_size=100)
            for r in range(n_runs)]


def _mean_fn(draws):
    return 1.0


def test_bootstrap_floor_override_is_opt_in() -> None:
    """A 1 000-completion run is INSUFFICIENT under the frozen 2 000 floor and not under the v4 1 000
    floor; without the keyword the result is the earlier one."""
    runs = _runs(3, 1000)
    comp = {f"r{r}": 1000 for r in range(3)}
    kw = {"observed_fn": _mean_fn, "predicted_fn": _mean_fn, "metric_kind": "mean", "completions_by_run": comp,
          "unresolved_by_run": dict.fromkeys(comp, 0)}
    legacy = unc.evaluate_near_zero_or_relative_metric(runs, **kw)
    assert "INSUFFICIENT_COMPLETIONS" in legacy["reasons"]
    v4 = unc.evaluate_near_zero_or_relative_metric(runs, **kw, completion_floor=unc.v4_completion_floor("E3:0.20"))
    assert "INSUFFICIENT_COMPLETIONS" not in v4["reasons"]

    tail_kw = {"observed_p99_fn": _mean_fn, "predicted_p99_fn": _mean_fn, "is_tail_cell": True,
               "completions_by_run": {f"r{r}": 5000 for r in range(3)}, "unresolved_by_run": dict.fromkeys(comp, 0)}
    runs5 = _runs(3, 5000)
    assert "INSUFFICIENT_COMPLETIONS" in unc.evaluate_tail_p99_metric(runs5, **tail_kw)["reasons"]
    assert "INSUFFICIENT_COMPLETIONS" not in unc.evaluate_tail_p99_metric(
        runs5, **tail_kw, completion_floor=unc.v4_completion_floor("E3:0.75"))["reasons"]
