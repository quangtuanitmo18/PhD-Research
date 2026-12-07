# Pilot-2 W/S/T completeness recount (2026-12-07)

- **Why:** reviewer note of 2026-12-07 (post-signature batch of record 1, SIGNED 25a7186): the reviewer
  reported that pilot 2's `request_rows` are 19 030 rows, 0 missing W/S/T, 0 not state-qualified, all
  COMPLETED. This bundle recounts it independently.
- **Classification:** PILOT_ONLY. Engineering/pilot evidence, not main or FINAL evidence.
- **Input (read only, nothing written there):**
  `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001`, files
  `runs/<run_id>/observations.json` (26 runs); `raw/<run_id>/observations.json` (26 runs) as a cross-check.
- **Script:** `scripts/count_request_rows.py` (SHA-256 `28e67414d178068e0991cb2fac27b997bcca8c1bc53755fb8e4d0380a52595db`).
  It prints counts and run ids only, never prompt or output text.
- **Command (ran 2026-12-07, Python 3.12.14 from the Paper 1 venv, isolated mode), from this directory:**

  ```bash
  /Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python -I \
    scripts/count_request_rows.py ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001 \
    > outputs/counts.json
  ```

- **Output:** `outputs/counts.json` (SHA-256 `1017117159146f48606f61acbe8e10c64306aeccee7d8aa53ec7968a0f484b1b`), totals and per-run counts.

## Result (ran)

| Count | runs/ | raw/ | Reviewer |
|---|---|---|---|
| Runs | 26 (all `COMPLETE`) | 26 (all `COMPLETE`) | 26 |
| `request_rows` | 19 030 | 19 030 | 19 030 |
| Rows missing W_ms | 0 | 0 | 0 missing |
| Rows missing S_ms | 0 | 0 | |
| Rows missing T_ms | 0 | 0 | |
| Rows missing any of W/S/T | 0 | 0 | |
| `state_qualified` not true | 0 | 0 | 0 |
| `request_status` | COMPLETED 19 030 | COMPLETED 19 030 | all COMPLETED |

The reviewer's figures are reproduced exactly; the `runs/` and `raw/` copies give identical counts
(`runs_and_raw_counts_equal: true`). "Missing" means absent, null, or not a finite number.

## Limits

- Counts only: no check of the values themselves (e.g. W + S = T, non-negativity) beyond finiteness.
- Split of the 19 030 rows (from `outputs/counts.json`, per run): 17 490 in the non-E1 (NATURAL_EOS)
  runs, matching record 1 §6, and 1 540 in the four E1 (FIXED_LENGTH) cells. Record 1 §6 quotes 1 760
  FIXED_LENGTH attempts; this bundle does not reconcile that figure with the 1 540 rows. The sum of the
  runs' `completed_count` is 19 030, equal to the row count.
