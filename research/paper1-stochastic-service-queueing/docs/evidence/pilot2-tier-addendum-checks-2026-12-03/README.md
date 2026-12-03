# Tier addendum: script checks (2026-12-03)

Engineering checks of the scripts for the draft addendum `docs/decisions/2026-12-03-paper1-pilot2-community-tier-addendum.md`, item 4 of the reviewer ruling "2026-12-03 (tier)". No pod, no spend.

| File | What | Result |
|---|---|---|
| `balance-spend-checks.txt` (`run-checks.sh`) | `p2_checks.py balance` and `spend` at 2.19 and 1.39 USD/h, just below and at each threshold, plus bad input | every case as expected (`UNEXPECTED count: 0`) |
| `mac-driver-tier-checks.txt` | `p2-mac.sh c0` without `P2_TIER`, `c1` with an unknown tier, `c1` with `COMMUNITY` (prints the create request and writes `c1.env` to a scratch folder) | refused, refused, recorded |

**Not verified**
- Any Community host. There was no Community A100 SXM stock at the read.
- The full rental-day chain with the scaled rules. The pod-side scripts are unchanged except the `c8-main.sh` stop message, and `p2_checks.py` runs the same functions on the pod.
