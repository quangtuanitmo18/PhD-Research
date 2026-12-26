# Tier addendum: C0 at 30 h x rate, script checks (2026-12-03)

The C0 balance rule of the draft addendum is lowered from 32 h × rate to 30 h × rate. The researcher reported in chat that the reviewer agreed. These are the `p2_checks.py` checks rerun with the new rule. No pod, no spend.

- `balance-spend-checks.txt` (from `run-checks.sh`): every case as expected (`UNEXPECTED count: 0`).
  - At 2.19 USD/h: C0 65.69 is refused, 65.70 passes.
  - At 1.39 USD/h: C0 41.69 is refused, 41.70 passes, and the balance read on 2026-12-03 (41.80) passes.
  - Sign 4, the balance stop and the spend stop are unchanged from the first run (`../pilot2-tier-addendum-checks-2026-12-03/`).
- The Mac-driver tier checks of the first run still apply. `p2-mac.sh` changed only in a usage comment.
