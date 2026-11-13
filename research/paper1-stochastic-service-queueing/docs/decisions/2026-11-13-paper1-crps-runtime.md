# Paper 1 decision record: online CRPS runtime, D-R5 option (b) (2026-11-13)

**Status: PARTLY SIGNED by the researcher on 2026-11-13 ("oke chốt theo bạn đi", given in
another session and confirmed in this session: "Đúng, ghi vào record"): b1 yes (including
persisted per-row results and resume), b2 and b4 not now. The CPU-time threshold and the b3
parameters stay open. Contains no data.** Follows D-R5 of the signed record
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
| Acceptable CPU time per step | ____ hours (open; to be fixed with b3 after a subsample-size analysis on rehearsal data) | ____ |
| If needed: b3 with subsample size ____ (rows per stratum / run), seed ____ | open | ____ |
| b2 / b4 | ☑ not now | same as b1 |
