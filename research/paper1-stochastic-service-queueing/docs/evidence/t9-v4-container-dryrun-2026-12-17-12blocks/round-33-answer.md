# Answer to reviewer round 33 (2026-12-17)

Code branch `feature/paper1-main-campaign-code` at the commit of this file; records branch `feature/paper1-v4-run-limits` at `586487b`.

**A.1** Signed in the researcher's own words: "kí 12 block", 2026-12-17 14:30 MSK, typed in reply to the request for his
confirmation of this addendum and the 12-block choice (records `586487b`, file SHA-256 `87a9a3c9…`). The words do not
cite the commit `c3e69a1`; it is the only pending 12-block record. If you need the commit named, the researcher re-types
one longer line; nothing else changes. Delegated approval kept as a history row; status line corrected.
**A.2** Rule in CLAUDE.md guardrail 5 (`2c2174b`) and P1 §6 (records `fc169a0`). **A.3** Reviewer row as given (`5c8a773`).

**B.1** `src/paper1/engine_overhead_analysis.py` (t df5, `_BLOCK_COUNT = 6`) is the MLX six-block Mac gate (module
docstring). No `nvidia_*` module imports it; `nvidia_release.py:349` lists it only as a release file. It never reads an
NVIDIA qualification report.
**B.2** (`scratchpad/batch/r33-b2-limits.md`, read-only audit): no limit refuses qualify at 12 blocks. No attempt cap,
request budget, ledger/spool/trace/report size cap, file-count, open-file or port-count limit for qualify in the release or
the v4 configs (the v4 configs' qualification limits belong to the closed-loop capacity replicates). Margins below 2×:
operator qualify caps 1.5× (by the P1 rule; seconds bind below 2.19 USD/h); whole-rental cap ≈ 1.7×; test driver qualify
timeout 3 600 s ≈ 1.9× of the 1 884 s now measured; T9 cap re-sized (C.3). Only refusal path: `BudgetExceededError` →
`QUALIFY_EXCEPTION_BudgetExceededError`, rc 2. vLLM logs: 134 starts × 256 MiB cap = 33.5 GiB worst case vs the 100 GB
preflight floor; logs are truncated, not refused.

**Build** on `dd90185` after "Đồng ý build": image manifest `sha256:084c5cc5…4c01`, release `67d562f3…`, recount PASS. Not pushed.

**C (container, `docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/`, PASS)**
- C.1 qualify QUALIFIED: 144 rows (72 per model, 36 per cell, blocks 0–11), 12 096 attempts, 134 server starts,
  1 884 s (6 blocks: 962 s; ratio 1.96).
- C.2 `mr-mac.sh host-screen`: HOST_OK, `n_blocks` 12 in all 4 cells (JSON field; no literal "n = 12" line).
- S5r 6 runs: 1 095 s; freeze FEASIBLE with TIMING_PRIOR; rehearsal-check all true; no REHEARSAL_L7_NOT_APPLIED.
- C.3 T9 sheet: expected 9.31 h (S5 6.65 h, S4 1.12 h, S5r 0.34 h, other 2.32 h incl. S4), hard cap 14 h (1.5 × 9.31),
  checkpoint 10 h; go-check prints both; pins 67d562f3 and digest 084c5cc5 (marked "not pushed"). New S5/S4 times are
  scaled from the measured qualify ratio, not measured. Tests: test_t9_v4_scripts + test_in_image_suite 40 passed.
- C.4 `mr-mac.sh requalify` (one per campaign; caps from mr-caps.env; second call exits 3 = stop and ask), sheet section H
  with all five campaigns and the missing FINAL qualify line (`10aa46f`); 4 new tests red → green; main-rental tests 111
  passed; operator-sheet tests 12 passed; driver dry run only. P1 §10 re-qualify step (records `c1ac2ce`).

**D** P1 §3.3b already shows 140.5–146.4 h and 278.6 h (with re-qualify rows) beside 253.5 h.

**Next**: push (researcher's docker login and approval) → registry digest = 084c5cc5 → new template by digest → "go" T9 (cap 14 h).
