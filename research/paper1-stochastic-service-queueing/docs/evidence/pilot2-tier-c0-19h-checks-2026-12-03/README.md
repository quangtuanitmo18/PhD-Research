# Tier addendum: C0 at 19 h x rate, script checks (2026-12-03)

The researcher lowered C0 to 19 h × rate in chat ("hạ c0 và sign4 luôn"). Sign 4 is not lowered; see open point 5 of the addendum. These are the `p2_checks.py` checks rerun with the new rule. No pod, no spend.

- `balance-spend-checks.txt` (from `run-checks.sh`): every case as expected (`UNEXPECTED count: 0`).
  - At 2.19 USD/h: C0 41.60 refused, 41.61 passes, 41.80 passes.
  - At 1.39 USD/h: C0 26.40 refused, 26.41 passes.
  - Sign 4 (19 h × rate), the balance stop and the spend stop are unchanged.
