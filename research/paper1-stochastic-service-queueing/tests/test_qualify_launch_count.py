"""Server starts of one ``paper1ctl qualify`` on the fake engine, as a function of the overhead block schedule.

Moved out of ``tests/test_t3_rental_day_chain.py`` (reviewer round 37, item 1): that file holds only its two
``slow`` chain tests, as ``tests/test_slow_test_policy.py`` pins. The chain test imports the helper from here.
"""

from __future__ import annotations

from paper1.nvidia_qualification import (
    OVERHEAD_BLOCK_ORDERS,
    OVERHEAD_BLOCK_SCHEDULE,
    OVERHEAD_REGIMES,
)


def _expected_qualify_launches(schedule) -> int:
    """Server starts of one qualify: per model, one start per run of equal consecutive conditions over
    both regimes, plus one extra C start per regime. Pinned against the 6-block design (70 = 2 x (C 14 +
    A/B 21)); the signed 12-block addendum (2026-12-17) doubles the schedule, so the count follows it."""
    seq = [c for _ in OVERHEAD_REGIMES for block in schedule for c in block]
    runs = sum(1 for i, c in enumerate(seq) if i == 0 or seq[i - 1] != c)
    return 2 * (runs + len(OVERHEAD_REGIMES))


def test_expected_qualify_launches_matches_the_six_block_pin() -> None:
    assert _expected_qualify_launches(OVERHEAD_BLOCK_ORDERS) == 70
    assert _expected_qualify_launches(OVERHEAD_BLOCK_SCHEDULE) == 134
