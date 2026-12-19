# Paper 1 decision record: gate A3 = STOP on the frozen-chain S11 (WP), what to do (2026-12-19)

- **Status:** **SIGNED 2026-12-19 13:39 MSK by the researcher, option (i)** (signature table below). Earlier status: DRAFT, not signed. For the reviewer (round 38 item 4), then the researcher's own words naming this record
  and the option chosen (CLAUDE.md guardrail 5). It blocks the P1 signature (reviewer round 38 item 4). No code, config,
  asset, image or pod follows from this file before the signature.
- **Category: B.** Reason: A3 is a clause of a signed Category B record (the sample-size record, below). That clause says work
  stops and is reported; it does not say how work resumes. Resuming past a signed stop under the signed design (option (i))
  decides whether the campaign continues on a gate that came out STOP, and option (ii) changes n, seeds and the E3 ceiling of
  the signed record. Either way it is a decision on a signed methodological rule, not a code fix (Category A).
- **What it does not change:** the 1.5 threshold, the gate code (`analysis/rehearsal/s11_v4.py:58-61`, `:167-199`), the gate
  result (STOP stands), any estimator, tolerance, split, seed or run table under option (i).
- **Evidence:** code branch `feature/paper1-main-campaign-code`, commit `efb6efa`,
  `docs/evidence/a3-gate-analysis-2026-12-19/` (README §0–§7; script `a3_analysis.py` SHA-256 `6fe6f9c0…d014`; output
  `outputs/a3-analysis.json` `13e86bff…c52`). Inputs: S11 bundle `docs/evidence/s11-frozen-chain-2026-12/` (commit
  `687c502`; `outputs/WP/compare.json` `a3.rows`, `outputs/WP/chain/evaluate/final-evaluation-v4.json`) and the planning
  output `docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json` (`c46fa4a4…`, its pinned value).
  All data are synthetic (S11 worlds; planning world calibrated to pilot 2). No FINAL data was read.

## 1. Where A3 is defined

- **Rule:** signed sample-size record, `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:47` (this branch;
  SIGNED revision 4, researcher 2026-12-05, Category B): "**A3 (gate on S11, ruled 2026-12-04).** S11 on the frozen chain
  stays a gate before DEV. **If any S11 half-width exceeds the planning half-width of the same cell (evidence §4a–§4c) by more
  than 1.5 times, work stops and is reported** before DEV." Also in the same record `:811` (step 17) and `:979`.
- **Implementation:** `analysis/rehearsal/s11_v4.py:167-199` (`a3_compare`), constants `:58-61` (code branch). Ratio = chain
  CI half-width / planning `hw8` (0.85, 0.92) or `hw6` (other loads) of the cell `"<load>:<signed n>"`; H2 uses its paired
  interval; STOP iff any ratio > 1.5.
- **Result** (S11 README §4, `687c502`): **STOP**, 32 of 74 ratios > 1.5; 24 L1-const keys not gated.

## 2. Findings (evidence README §2–§6)

**(a) The 74 rows** (median; rows > 1.5 of 6 per metric):

| Model | P_d0 | mean | p95 | p99 | Rows > 1.5 / rows |
|---|---|---|---|---|---|
| L1 | 0.98 (1) | 0.81 (1) | 1.12 (1) | 1.13 (1) | 4 / 24 (max 2.12) |
| M3-online | 1.39 (3) | 1.17 (2) | 1.47 (3) | 1.43 (2) | 10 / 24 (max 2.18) |
| M3-oracle | 1.41 (3) | 3.51 (6) | 1.49 (3) | 2.25 (5) | 17 / 24 (max 26.78) |
| H2 p99 | | | | 0.88 (0.85), 1.51 (0.92) | 1 / 2 |

All 14 medians the reviewer computed are reproduced exactly. Quartiles, max and per-load ratios: evidence README §2.

**(b) M3-oracle is not comparable** (verified from code). Planning README line 27: "They are **not** the output of the frozen
FINAL chain, and they do not test the chain." Planning code `scripts/s11_planning.py:193-195`, `:198`: M3-oracle is one
deterministic replay with the world's own realised N on the same schedule (`:178`), service `work × tpot(C_adm)` (`:140`,
`:152`), no replication and no random draw. The chain's M3-oracle (`analysis/main/pipeline_v4.py:2848-2877`) uses the fitted
`*_rho` kernel with random draws. The planned half-width (0.0013 for mean at 0.92) omits the fit error and service randomness
by construction. Inferred, not tested: the planning M3-online also uses deterministic service with a correct length model
(`:189-192`), so part of the M3-online excess may be a different estimand rather than a precision shortfall.

**(c) Consequences on WP.**
- PASS / FAIL / INCONCLUSIVE over 24 cells each: L1 5 / 12 / 7; L1-const 1 / 16 / 7; M3-online 15 / 6 / 3; M3-oracle
  19 / 1 / 4 (per load: evidence README §4).
- H1 HOLDS (L1 mean PASS at 0.20–0.75; p99 at 0.92 FAIL). H2 HOLDS (0.85 [0.031, 0.108]; 0.92 [0.102, 0.235]; with the
  planned half-width still above 0). H4 HOLDS (4 of 4 loads; not gated). RQ3 REPORTED (descriptive).
- With the chain's own mean error and the planned half-width, **no M3-online verdict and no H1, H2 or H4 result changes**.
  The only cell where a wider-than-planned half-width blocked a decisive verdict is **M3-oracle p99 at 0.92** (INCONCLUSIVE;
  PASS with the planned width), a non-comparable row. M3-online's departures from the planning expectation (0.85 and 0.92
  FAIL/INCONCLUSIVE where planning expected PASS) come from its mean error (−0.12 to −0.36), not from the width.

**(d) Spread of the ratio itself.** Both chain and planning use the t interval with the same t_{n−1}
(`uncertainty.py:1120-1160`; `s11_planning.py:204-208`), so ratio = S_chain / SD_plan. With the planning SD estimated from
16 seeds and true ratio 1: ratio² ~ F(n−1, 15). 95 % range 0.39–1.89 (n = 6) and 0.47–1.81 (n = 8);
P(ratio > 1.5) = 0.10 and 0.09. (If the planning SD were exact: χ²_{n−1}/(n−1), 0.41–1.60 and 0.49–1.51, P = 0.047, 0.028.)
About 2.4 of 24 L1 rows are expected above 1.5 by chance; P(≥ 4) ≈ 0.20. **The 4 L1 rows are within noise. The 10
M3-online rows are not** (P(≥ 10) ≈ 4 × 10⁻⁵, rows assumed independent, which understates the spread).

## 3. Options for the researcher

**(i) Go on with the signed sample size.** STOP is recorded as it stands; the gate and the 1.5 threshold are not edited.
- Record M3-online as a **power limitation** in P1 §8 and in the paper: on the synthetic WP world its half-widths were
  median 1.40 × planned (max 2.18), so M3-online cells may be INCONCLUSIVE more often than planned, chiefly at 0.92 and for
  P_d0 at 0.20–0.40.
- Record M3-oracle's A3 rows as not comparable (§2 (b)) and the L1 excess as within the ratio's sampling spread (§2 (d)).
- Cost: none in GPU time. Text only: P1 §8 line, paper limitation sentence.
- Risk: some M3-online verdicts in the real campaign may be INCONCLUSIVE for lack of precision; on WP none was.

**(ii) Stop and revise the sample size.** Seeds added per load until the chain half-width ≤ 1.5 × planned at that load's
largest gated ratio, assuming the chain's per-seed SD on WP holds (evidence README §6):
- M3-online rows only: +18 E3 runs (0.20 +3, 0.40 +3, 0.75 +4, 0.85 +1, 0.92 +7), **about 28.9 GPU-h, 63 USD**.
- L1 + M3-online + H2 rows: +23 runs, **about 39.3 GPU-h, 86 USD**. M3-oracle cannot be reached (ratio 26.8) and is excluded.
- Assumptions: `cost_model.py` `open_run` (λ̂_cap 7B 1.5254 rps, 100 warm-up, 1.1 attempts per completion, overhead 0) at the
  signed n per run; 2.19 USD/h (pre-authorization record `docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md`
  §3.2); E3 collect time only.
- Not costed: E3 completions rise from 213 328 to about 322 000 or 364 000, above the signed E3 ceiling of 220 000
  (sample-size record `:38`); new FINAL seeds and assets, configs and a sample-size amendment (Category B); the cap table and
  balance schedule of the pre-authorization record recomputed (expected rental 141–147 h rises by about 20–28 %); S11 re-run
  on the frozen chain (about 11 h Mac CPU) and re-review. The SD that would drive the seed count is from a synthetic world;
  the real one is unknown.

**Reviewer's recommendation (round 38 item 4 (e)):** option (i). "Do not change the 1.5 threshold and do not edit the gate."

Claude Code's reading (not a recommendation of record): the evidence of §2 (c) supports (i). On WP the excess width changed no
M3-online, H1, H2 or H4 result, and (ii) would spend 63–86 USD and a Category B amendment on a seed count derived from a
synthetic SD.

## 4. If signed

- Option (i): P1 §8 gains one line on the M3-online power limitation and the M3-oracle non-comparability; the S11 result slot
  of P1 is filled with "A3 STOP, resolved by record 2026-12-19 option (i)". Then the reviewer reads P1 (round 38 item 6).
- Option (ii): a sample-size amendment is drafted (Category B), then the steps listed in §3 (ii).

## 5. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | reviewer (round 39) | 2026-12-19 | "Đã đọc bản ở f42485d ngày 2026-12-19 (vòng 39); không phản đối; khuyên phương án (i)." |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-19 13:39 MSK | "kí biên bản A3, phương án (i)" (in chat, his own words, naming this record and option (i); an earlier bare "kí" was not recorded as a signature because it named neither) |

Option chosen: ______ (i) / (ii). Left blank: this record is a DRAFT and is not signed.
