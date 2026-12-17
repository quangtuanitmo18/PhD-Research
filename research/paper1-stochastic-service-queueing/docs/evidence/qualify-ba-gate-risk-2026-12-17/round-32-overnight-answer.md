# Answer to reviewer round 32 + overnight work (2026-12-17)

Code branch `feature/paper1-main-campaign-code` at `647ded6`; records branch `feature/paper1-v4-run-limits` at `65a2ff0`.

1. Researcher chose 12 blocks; addendum revised per A.2–A.5 (`eefbff5`) and SIGNED by delegation (`c3e69a1`; quote:
   "b giúp tôi duyệt nhá, giừo tôi đi ngủ b làm hết nhé"). Reviewer row still blank: please read the revised text. If you
   object, the code change is reverted before any push. After the signature one rounding fix: 278.6 h × 2.19 = 610.13 →
   610.2 USD (was 610.1), `65a2ff0`, also in P1 §3.3b.
2. Code (`7ec8184`, `ac06215`, `7d75e1d`): constants listed in batch plan "Overnight 2026-12-17". Coverage minimum became
   10 of 12 blocks (was 5 of 6) — please confirm this reading of "same rule, scaled".
3. Re-sync `65d867e`: release.json `67d562f3…`, 104 files, descriptor verified.
4. Tests: pin files 145 passed / 7 failed (same 7 fail before the change); pre-G1 parts 1–4 4,478 passed / 25 failed /
   1 skipped, all 25 environmental (20 port 8000, 5 untracked asset trees). This is NOT G1.
5. Round 32 C/D/E done (`3292136`, `64488f7`, `ac06215`).
6. Still to do: G1 (needs port 8000, disk, prepare-assets), build, container run to S5r, T9 sheet pins, push, T9.
