# Paper 1 — DR-4 §7 amendment: the run table of pilot v4

- **Date:** 2026-11-16
- **Status:** **SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-16** ("Pilot v4
  table: ký 26 runs / 17 500 as the replacement of 'about 40 runs, 18 700' in DR-4 §7 (signed
  line, 2026-11-16), with two changes"; the text was prepared in the review session and pasted
  by the researcher). Contains no data.
- **Amends:** `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` §7 (the pilot's cells and
  counts) and §4 M3 (how the KV peak is sampled). That record is not edited — its SHA-256 is pinned by
  the sample-size tool (`analysis/preregistered/sample_size_open_loop.py`), so not even a
  pointer is appended to it; this record replaces the two passages.
- **Why an amendment:** DR-4 §7 says "pilot v3 cells as configured (31 runs)". Sixteen of them
  (E1 with NATURAL_EOS on a single L bin, and E2) have no prompt rule in campaign v4 and are
  not in the v4 cell table. The pilot is diagnostic: no pilot number fits or selects a model
  (D-G3), so its size is not a scientific quantity.

## 1. Run table (schema 1.3.0, `PILOT_ONLY`; seed 11 → TRAIN, seed 47 → SELECTION)

| # | Stage / cell | Model | Mode, arrivals | Seeds | Completions per run | Runs | Completions |
|---|---|---|---|---|---|---|---|
| 1 | E1 / P02–P05 | 7B | FIXED_LENGTH, sequential | 11, 47 | 200 | 8 | 1 600 |
| 2 | CL-MIX1 / K01, K04, K16 | 7B | NATURAL_EOS, sequential (K01) / closed loop | 11, 47 | 200 | 6 | 1 200 |
| 3 | OPEN-DEV / RHO040, RHO075 | 7B | NATURAL_EOS, Poisson | 11, 47 | 200 | 4 | 800 |
| 3a | OPEN-DEV / RHO092 (seed 11) and RHO092-S (seed 47) | 7B | NATURAL_EOS, Poisson | 11; 47 | 200; 500 | 2 | 700 |
| 4 | OPEN-DEV-LONG / RHO075 | 7B | NATURAL_EOS, Poisson | 11 | 5 000 | 1 | 5 000 |
| 5 | OPEN-DEV-LONG / RHO092 | 7B | NATURAL_EOS, Poisson | 47 | 5 000 | 1 | 5 000 |
| 6 | OPEN-DEV-NOSAMPLER / RHO092 | 7B | NATURAL_EOS, Poisson, KV sampler off | 47 | 1 000 | 1 | 1 000 |
| 7 | PILOT-E6 / BURST075 (Gamma α = 0.5) | 7B | NATURAL_EOS, Gamma renewal | 11 | 1 000 | 1 | 1 000 |
| 8 | CL-MIX1-3B / K04 | 3B | NATURAL_EOS, closed loop | 11 | 200 | 1 | 200 |
| 9 | OPEN-DEV-3B / RHO075 | 3B | NATURAL_EOS, Poisson | 11 | 1 000 | 1 | 1 000 |
| | **Total** | | | | | **26** | **17 500** |

"26 runs, 17 500 completions" replaces "about 40 runs and 18 700 completions" of DR-4 §7.

Implementation notes (not part of what was signed; the numbers above are unchanged by them):

- A cell has one completion target, so the seed-47 run of OPEN-DEV at ρ 0.92 (500 completions)
  is its own cell `RHO092-S`; the seed-11 run (200) is `RHO092`.
- The pilot's E6 stage is named `PILOT-E6`, because `E6` is a FINAL stage in the contract
  (FINAL split only) and the pilot run is a TRAIN run.

## 2. Signed changes to the proposed table

1. **Row 6 reuses the request rows and the arrival schedule of row 5** for its 1 100 attempts,
   through the same source map as E6. The only difference between row 5 (first 1 100 attempts)
   and row 6 is the sampler. Rule in the workload builder: a run with `request_sequence_from`
   takes its source's measurement arrivals exactly when both have the same arrival mode, load
   and inter-arrival shape; otherwise (E6: Gamma against Poisson) it keeps its own arrivals.
   A reuse with the same arrival mode at another load is refused.
2. **Row 4 is a triple source** (τ̂ of R4.6, request rows of row 7, CAP-CAL pool of 7B) and
   **row 9 is the CAP-CAL pool of 3B.** Accepted because CAP-CAL replays the *pre-generated
   rows* of the source run (prompt, output cap, order); it never reads a measurement of that
   run, so nothing measured leaks into the calibration.

## 3. Signed answers to the S8 questions

- Q1–Q6, Q8, Q10, Q12 accepted as proposed in
  `docs/plans/2026-11-16-paper1-v4-s8-pilot-checks-plan.md`.
- **Q5 / M3.** For campaign v4 the KV-cache peak is sampled by a separate process at 1 Hz,
  started around each run; the in-process telemetry thread is not used. Its effect is measured
  by the pair of rows 5 and 6. **Criterion stated in advance:** the p99 generator lag may rise
  by at most 1 ms with the sampler on. Verdict from the paired bootstrap interval of
  `p99(on) − p99(off)`: `PASS` if the upper bound is at most 1 ms, `FAIL` if the lower bound is
  above 1 ms, `INCONCLUSIVE` otherwise (reported; the sampler stays on).
- **Q7 / M8.** N repeatability is reported, not gated, and **per MIX1 mark**.
- **Q11.** The pilot's CAP-CAL sources are row 4 (7B) and row 9 (3B); the pilot has no
  fallback seed. They differ from the DEV source (OPEN-DEV ρ 0.75 seed 11 of the DEV campaign).
  **The pilot's λ̂_cap is a pilot number and is never used for DEV or FINAL.** Mark shares of
  the two sources, fixed by their run ids: 7B first 1 100 requests 283 / 265 / 276 / 276 and
  whole pool 1 397 / 1 428 / 1 327 / 1 348; 3B 266 / 293 / 268 / 273 — both inside ±3 points.

## 4. Also decided with this record (qualify)

Every exit of `qualify` writes a failure record with a reason (no bare exit code), and a
failed attempt renames any earlier QUALIFIED report in the same directory.
