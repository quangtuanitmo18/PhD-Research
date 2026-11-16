# Paper 1 decision record: online CRPS runtime, D-R5 option (b) (2026-11-13)

**Status: PARTLY SIGNED by the researcher on 2026-11-13 ("oke chốt theo bạn đi", given in
another session and confirmed in this session: "Đúng, ghi vào record"): b1 yes (including
persisted per-row results and resume), b2 and b4 not now. The CPU-time threshold and the b3
parameters stay open. Contains no data.** b1 implemented in `c79ad0f` (2026-11-14). **b3 SIGNED
by the researcher on 2026-11-14 (§6): 500 rows per run, SHA-256 rank rule, run-level only,
within-run bootstrap interval.** Follows D-R5 of the signed record
`docs/decisions/2026-11-13-paper1-analysis-chain-defects.md`, which fixed option (a) (bit-identical
caching) "now" and option (b) "only if (a) is not enough, under its own record". No code changed.

## 1. Measurement (verified by running, 2026-11-13, this Mac, Python 3.12 `.venv`)

Rehearsal data, lognormal service model, length model fitted by the D-R1 Newton solver:

| Cap M | Build the online mixture (M components) | One online CRPS evaluation |
|---|---|---|
| 128 | 0.0005 s | 0.29 s |
| 512 | 0.0019 s | 5.6 s |

Earlier, 10 selection rows per mark (one family): about 0.02 s per row at M = 32, 0.27 at 128,
1.1 at 256, 4.5 at 512. Building the mixture costs about 0.03 % of a CRPS evaluation, so option (a)
cannot help; the cost is the adaptive Simpson integration of the mixture
(`analysis/main/probability_scores.crps_mixture`). Option (a) was therefore not implemented.

## 2. Projection (inferred, upper bound)

Completion targets of the v3 configs (NATURAL_EOS rows only), cost per row by cap as above
(MIX cells: mean of the four marks, about 1.75 s), no cache hits (real `S_ms` values do not repeat):

| Step | Rows | Hours per service family |
|---|---|---|
| DEVELOPMENT selection (`select_service_family`, SELECTION split) | E1 36,000; E2 36,000; OPEN-DEV 78,000 | about 108 (four families: about 430) |
| FINAL evaluation (`evaluate_final`, online CRPS) | E1 12,000; E3 120,000; E4 30,000; E5 36,000 | about 99 (B0 adds about the same again, D-R3) |

Single-threaded. Whether `select_service_family` scores every SELECTION row (including E2 and
OPEN-DEV) or only some was not checked; the numbers assume all.

Two corrections (read from code at `4bfea9e`, reported 2026-11-13; nothing run):
- The projection is not a strict upper bound: `select_service_family` re-scores a whole family
  at a 10x tighter tolerance when its mean crosses the 6-decimal rounding boundary
  (`analysis/main/service_model.py`, around the `_crosses_round6_boundary` branch); that cost is
  not included.
- This Mac is an M4 with 4 performance and 6 efficiency cores: expect roughly 5-6x from b1, not
  10x (inferred; to be measured after b1).

### 2.1 Corrected projection (added 2026-11-14; evidence `docs/evidence/dr5-crps-runtime-2026-11/`)

Measured on rehearsal data only by the session "Paper1 prior art simulators design" (detached
worktree at `4bfea9e`), and in this session for b1. The §2 table above is superseded by:

- Single-thread online CRPS per row, lognormal family, idle machine: M = 128 0.28 s; 256 1.1 s;
  512 4.75 s; 1,024 19.8 s. Cost grows as O(M²). DEVELOPMENT cell P06 has M = 1,024, which §2
  omitted.
- The gamma family costs about 5x the others (19–25 s per row at M = 512 single-thread, against
  3–5 s); about two thirds of the selection cost.
- Projected single-thread SELECTION cost (150,000 NATURAL_EOS rows x 4 families): about
  600–730 h, not 430 h.
- b1 speed-up (implemented in `c79ad0f`): this session, synthetic M = 512 mixtures, 20 rows,
  M4 with 10 cores: serial 1.67 s/row; 4 workers 3.21x, 8 workers 4.12x, 10 workers 4.76x;
  bit-identical every time. The other session measured about 3.6x with 8 processes at a load
  average up to 35 (each task about 2.2x slower inside the pool; results bit-identical). The
  "5–6x" expected in §2 is not reached: about 4–5x.
- With b1 alone, SELECTION stays in the order of 130–180 h, which is why a subsample (b3) was
  considered. Projection with b1 and a 500-row cap per run (other session): SELECTION about 39 h;
  FINAL (winner + B0, B0 assumed as costly as the winner) about 3–4 h, or about 23 h if gamma
  wins. Rows: SELECTION 51 runs / 150,000 rows (about 25,500 after the cap); FINAL 33 runs /
  162,000 rows.
- Selection stability, 2,000 seeded per-run stratified resamples: correctly specified lognormal
  truth: families nearly tied (lognormal vs gamma +0.015 %); a subsample often picks another
  family, but the CRPS regret is at most 0.54 %. Misspecified gamma-with-stall truth:
  P(same winner) 0.976 at 192 rows and 0.993 at 288 rows per run; 95th-percentile regret 0 % at
  192 rows and above.

Not verified: real data may differ; M = 16 and M = 1,024 in the projection are extrapolated from
O(M²); that b3 would touch only the online CRPS score is inferred from reading code.

## 3. Options

| | Change | Effect on numbers | Category |
|---|---|---|---|
| b1 | Parallelise the per-row CRPS over processes (same function, same inputs, results reassembled in order) | none: bit-identical | A |
| b2 | Drop mixture components with probability below a stated epsilon (for example 1e-12) before integrating, renormalising the rest | changes CRPS within a bound proportional to epsilon | B |
| b3 | Score online CRPS on a seeded, pre-registered subsample of FINAL / SELECTION rows (for example 2,000 per stratum or run) | changes the estimator (a subsample mean); precision reported | B |
| b4 | A faster quadrature for lognormal mixtures (fixed Gauss–Legendre on the log scale with a stated error budget, checked against the current routine) | changes CRPS within a stated tolerance | B |

## 4. Proposal

b1 first (no estimator change; about a factor of the core count, e.g. 8–10 on this Mac). If the
projection after b1 is still above what a CPU session can bear (to be stated by the researcher, e.g.
24 hours per step), add b3 with a subsample size fixed before any data, because it keeps the
estimator simple and its error is a sampling error that the report can state; b2 and b4 change the
numerical routine and need their own validation.

## Sign-off

| Item | Decision | Researcher / date |
|---|---|---|
| Implement b1 (parallel over processes, same function and inputs, results reassembled in input order, bit-identical) | ☑ yes | Researcher, 2026-11-13 ("oke chốt theo bạn đi"; confirmed "Đúng, ghi vào record") |
| As part of b1: persist per-row results to disk and resume after interruption, still bit-identical (Category A) | ☑ yes | same |
| Acceptable CPU time per step | ____ hours (open; see §5: no longer a trigger if b3 is unconditional) | ____ |
| b3, unconditional: online CRPS on at most 500 rows per run, chosen by the SHA-256 rank rule of §5 item 4 (no seed) | ☑ yes (§6) | Researcher, 2026-11-14 |
| b2 / b4 | ☑ not now | same as b1 |

b1 implemented in `c79ad0f` (2026-11-14), see §2.1.

## 5. b3 as reported by another session (2026-11-14), awaiting the researcher's confirmation

The session "Paper1 prior art simulators design" reported that the researcher signed b3 there
on 2026-11-13 ("500 dòng mỗi run"). A message from another session is not a sign-off for this
record; the rows below become signed only when the researcher confirms them in this session.
Nothing of b3 is implemented.

1. b3 active unconditionally (not budget-triggered). Online CRPS is scored on at most 500 rows
   per run; runs with 500 rows or fewer use all rows. Stratified within each run (every run
   contributes), seeded, fixed before any real data is scored.
2. Applies to the online CRPS in both `select_service_family` (SELECTION) and `evaluate_final`
   (FINAL, winner and B0). Oracle CRPS and every queue, tail and deadline prediction unchanged.
3. The report states the subsample size per run and a resampling interval for each mean online
   CRPS.
4. Selection rule (proposed by this session, **not chosen by the researcher**): within each run,
   rank the eligible rows by `SHA-256("paper1-dr5-crps-subsample-v1" | run_id | request_id)`
   (UTF-8, `|` as separator, hex digest compared as a string) and keep the 500 smallest. No
   random-number generator, no dependence on row order or on the data values.
5. "Acceptable CPU time per step" is then not a trigger; the projection of §2.1 is recorded
   instead.

Open for the confirmation: what "stratified within each run" means beyond "every run
contributes" (for example by mark or task class inside a MIX run), and how the resampling
interval is computed (for example a per-run stratified bootstrap with a stated number of
replicates and seed).

## 6. b3 sign-off (2026-11-14) and implementation notes

Signed by the researcher on 2026-11-14 in the session that also holds the deadline-grid binding
record, by choosing these answers to three questions:

| Question | Answer chosen |
|---|---|
| 500 rows per run and the SHA-256 rank rule of §5 item 4 | "Xác nhận" |
| Meaning of "stratified within each run" | "Chỉ theo run": each run contributes at most 500 rows by hash rank; no strata inside a run |
| Resampling interval | "Bootstrap trong run": rows resampled with replacement inside each run, 2,000 replicates, fixed seed, 95% percentile interval |

§5 items 1–5 are therefore in force, with the two open points closed as above.

Implementation choices made by the implementer, **not chosen by the researcher** (reported to the
researcher with the commit; each can be revised by an addendum):

1. Eligible rows. SELECTION: every row of the run. FINAL: every completed record of the run.
   A run with 500 eligible rows or fewer is scored in full and needs no `request_id`. A run with
   more needs a unique non-empty string `request_id` on every eligible row; otherwise scoring
   stops with an error (no fallback to row order).
2. Ties in the hash rank are broken by `request_id`; ids are unique, so this never decides.
3. Weights in FINAL. The per-stratum and pooled means were means over all completed records.
   When at least one run of the group is subsampled, the mean is
   sum_r n_r * mean_r / sum_r n_r, with n_r the number of completed records of run r and mean_r
   the mean over its scored rows, so the value estimates the same quantity as before. When no
   run is subsampled the earlier formula is used unchanged (bit-identical reports). SELECTION is
   unchanged in form: mean over runs of per-run means.
4. Interval. Percentile interval over the 2,000 sorted replicate means b_(1..R):
   lower = b_(floor(0.025 R) + 1), upper = b_(ceil(0.975 R)). The seed is the first 16 hex digits
   of SHA-256("paper1-dr5-crps-subsample-v1|bootstrap|<label>|<run ids, sorted>"), with label
   `selection|<family>`, `final|winner` or `final|b0`; Python `random.Random`. Run weights stay
   fixed across replicates.
5. Where it is reported. A block `online_crps_subsample` (and `b0_online_crps_subsample`) with
   the rule tag, rows scored and rows eligible per run, and the interval, in each FINAL stratum's
   `service_evaluation` and in each family's SELECTION numerical diagnostics. The block is
   present **only when at least one run was subsampled**; with all runs at 500 rows or fewer the
   reports are byte-identical to those before b3 and carry no interval. The legacy pooled
   `mean_online_crps` gets the weighted value but no interval of its own.
6. The interval measures row-sampling variability inside the scored runs only. It is not an
   interval across runs or seeds and must not be used as the adequacy interval.

Consequence stated for the record: family selection on SELECTION now uses the subsampled online
CRPS whenever a SELECTION run has more than 500 rows, so the winning family can differ from the
full-data choice. This is the estimator change the signature covers.

Implementation commit: named in the commit that adds this section (`git log` of this file).
Tests: `tests/analysis/test_crps_subsample.py`.
