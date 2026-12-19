# Paper 1 pre-authorization of 2026-12-15: the main rental (caps, continue/stop rules, balance, pre-authorized decisions, deviations, rental-day sheet)

- **Status:** **SIGNED 2026-12-19 16:08 MSK by the researcher** (§11; reviewer round 40: no objection). Earlier status: FINAL DRAFT for the reviewer (round 36 C, 2026-12-17; Task 16 values and round-37 items 2026-12-18; round 38–39
  items 2026-12-19); **not signed**. Every number is quoted from a source with file and line, or is arithmetic on such numbers
  and marked **derived**. The Task 16 analysis code hash and the **S11 result** (§1, §3.6 item 8) are filled. The A3 gate
  record is **SIGNED** (2026-12-19, option (i), §1). No slot is empty.
- **Order (round 36 D, batch plan `:1395-1401` on the code branch at `4cd02ee`; rounds 37–39):** done: Task 16, S11, W1 at
  the signed design, the μ̂ re-run, the A3 record (signed by the researcher 2026-12-19). **Next:** the reviewer reads P1 → the
  researcher signs **naming this document** (§6, signing rule) → the researcher's "go" with the price and the balance read
  then (§5.5) → A100 rental. No pod before the signature.
- **Plan task:** P1 of the post-signature batch plan (`docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`, code branch
  `feature/paper1-main-campaign-code`, `:138-144`, ruling 4c). Appendix: the rental-day sheet (§10).
- **What a signature authorizes:** the cap table of §3 as the authorization ceilings of the main rental, the continue/stop rules
  of §4, the balance rule and top-up schedule of §5, the pre-authorizations of §6 for the operator session (Claude Code). It
  authorizes **no** spend by itself: pod creation needs the researcher's "go" in chat with the price of the day (§10 R1), and
  every top-up is the researcher's own console action (sample-size record, appended note `:996-1001`).
- **What it does not change:** no estimator, split, threshold, seed, run table, source digest or signed record. The stage caps of
  §3 replace the sample-size §6A.6 caps for DEV collect, FINAL collect, the top-ups and the whole rental under line 5 of the
  signed clarification note (§7 item 9); that takes effect only with the researcher's signature.
- **Category:** B for the caps and the pre-delegation (they fix when a stage or campaign stops); the rest restates signed rules.
- **Cost figures** come from `cost_model.closed_run` and the pilot-2 run table at 2.19 USD/h; server start and preflight are
  not priced (plan `:290`). They are not measurements. Fake-engine and CPU-pod times are engineering evidence only (CLAUDE.md
  guardrail 8).

## 1. Sources and the final cut

Records branch `feature/paper1-v4-run-limits` (paths under `research/paper1-stochastic-service-queueing/`; SHA-256 prefix in
brackets). None was edited by this record.

| Short name | File |
|---|---|
| sample-size record (SIGNED, rev. 4) | `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` [3933d6e7] |
| R1 = record 1 (SIGNED) | `docs/decisions/2026-12-07-paper1-pre-release-campaign-amendment.md` [f9776d5b] |
| R2 = record 2 (SIGNED) | `docs/decisions/2026-12-07-paper1-pre-dev-analysis-amendment.md` [967c29f5] |
| run-limits record (SIGNED, L1–L9) | `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md` [787aa5f1] |
| unconfirmed-stop note (SIGNED, U1–U7) | `docs/decisions/2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md` [2eefff80] |
| clarification note (SIGNED) | `docs/decisions/2026-12-08-paper1-post-signature-clarification-note.md` [9698a923] |
| FEWER record, G2 addendum, addendum 2 (SIGNED) | `docs/decisions/2026-12-09-paper1-fewer-selection-runs-record.md` [6a6fff75], `…-g2-addendum.md` [64861ca1], `docs/decisions/2026-12-14-paper1-fewer-selection-runs-addendum-2.md` [39d9d056] |
| WP5 gate-readings note (SIGNED) | `docs/decisions/2026-12-11-paper1-wp5-gate-readings-note.md` [08a54709] |
| Gap 1/6B record (SIGNED) | `docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md` [39309d34] |
| rehearsal-cap record (SIGNED 2026-12-15, option (b)) | `docs/decisions/2026-12-15-paper1-dev-rehearsal-cap-record.md` [c37b3b54] |
| **12-block addendum (SIGNED 2026-12-17, "kí 12 block")** | `docs/decisions/2026-12-17-paper1-qualify-overhead-gate-12-blocks-addendum.md` [87a9a3c9] |
| **A3 gate record (SIGNED 2026-12-19, option (i), "kí biên bản A3, phương án (i)"; Category B)** | `docs/decisions/2026-12-19-paper1-a3-gate-stop-record.md` [55b063e2] (full SHA-256 `55b063e2e9f3e2a7a353f0b39c2d2ae017d65f7bc01156d07ff94255eef8c86a` after the round-40 A.8 fix of its last line to "Option chosen: (i)"; was `1f37c987…` at `6f82d34`; reviewer line `3588417`) |

Code branch `feature/paper1-main-campaign-code` at `0c7124a` (base accepted round 38 item 5; = `4cd02ee` plus the operator-sheet gap-S1 commits `a3eb1ce`,
`0c7124a`: sheet, `mr-mac.sh`, `mr_checks.py` (one comment line), `mr-caps.env` (comments only) and their tests; `4cd02ee` =
`bdacd38` plus the round-36 entry of the batch plan `:1395-1402`). Later commits `3b177e6`, `e23b37e` add only the Task 16
evidence folder. SHA-256 re-computed on 2026-12-18 at `e23b37e` (equal to `0c7124a` for every file below):

| Short name | File |
|---|---|
| plan | `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md` [484781e5] (rounds 20–36 at `:676-1402`) |
| operator sheet ("sheet A–I") | `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md` [ca9fd659] (was [7dcf07c0] at `4cd02ee`) |
| pilot operator guide | `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md` (steps C0–C13) |
| main-rental scripts | `docs/plans/2026-12-05-paper1-main-rental-scripts/`: `mr-mac.sh` [85757efd], `mr_checks.py` [19d7976e], `mr-caps.env` [**52dd8df1** at `22ca519`; was c8fdf6bb at `0c7124a`], `mr-spool-pull-loop.sh` [bb156b32], `mr_host_screen.py`, `mr-lib.sh`, `mr-error.sh`; full SHA-256 below |
| Task 16 evidence | `docs/evidence/task16-hash-s11-2026-12-18/` (`task16-report.md`, `round-36-task16-answer.md`, `scratch/`), commits `3b177e6`, `e23b37e` |

Full SHA-256 of the three re-pinned scripts (`shasum -a 256` at `e23b37e`, equal at `0c7124a`; re-checked 2026-12-19 at code
HEAD `cd43104`: `mr_checks.py`, `mr-mac.sh`, `mr-spool-pull-loop.sh` and the operator sheet unchanged):
`mr-caps.env` **`52dd8df13fe2dd2590d7a421e9527e779dfe06d7d474123cc4106676539e2bd6`** at `22ca519` (whole-rental cap 280.1 h /
613.5 USD for row 9a, §7 item 13; its commit message: takes effect when P1 is signed, reverted if not; was
`c8fdf6bb6672d1d2a31bb0715cda6f71c3208601a9210b8b0402130f0258604d` at `0c7124a`, history);
`mr_checks.py` `19d7976e2c7e5d76329acfd03f1ecb08f086b637d24be17d7c9f535baf7be6f3`;
`mr-mac.sh` `85757efdecc4bd3e920a5b9e8552c86b112b4961936775030439da6a95e23ad2`.
Line references to `mr-mac.sh` below are at `0c7124a` (the header gained the `push-scripts` lines, so they moved from the
`4cd02ee` numbers); `mr_checks.py` line numbers are unchanged. `mr-caps.env` references are at `22ca519` (the whole-rental
comment is now `:55-58`, the values `:59-60`). The batch plan changed after `0c7124a` (SHA-256 `2313ed6f…` at `cd43104`, lines
inserted at `:1299` and `:1347`); P1's plan line references stay those of the pinned version [484781e5] at `0c7124a`. Later
code commits used here: `947836b`, `38f52d7` (W1 signed design), `efb6efa` (A3 analysis), `2cbb607` (μ̂ addendum), `22ca519`
(cap), `cd43104` (Plan D Task 16 correction).
| T9 evidence | `docs/evidence/t9-v4-reduced-2026-12-17/README.md` [b219fb5e], `round-35-answer.md` |
| push evidence | `docs/evidence/pass-v4-push-2026-12-17-12blocks/PUSH.md` [2ea7a84d] |

**Final cut (round 20 C.2 (6); filled 2026-12-17):**

| Item | Value | Source |
|---|---|---|
| release cut | release commit `dd90185` (G1 PASS); `environment/nvidia/release.json` SHA-256 `67d562f38d79c01080ddaba14663bdf6e9cbe28ae8456b9e147462b5afb7c739` (104 files), build code `308717d7…` | plan `:1318-1319`, `:1346-1347`; release.json re-hashed at `4cd02ee` (equal) |
| image | `tuanquang1811/paper1-nvidia-harness@sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01` (registry digest = build manifest digest; private repository) | PUSH.md `:16`, `:20`; plan `:1356-1358` |
| Runpod template | `mtqg07i5m1` (`paper1-harness-v4-12blk`, image by digest, read back equal) | PUSH.md `:18` |
| T9 result | **reduced T9 PASS** on 2026-12-17, pod `nl9zxcr6wwvrfs` (CPU `cpu3g`, fake engine), 2.36 h RUNNING → deleted; qualify 1 854.1 s (main7b 910 s, external3b 916 s), estimate 1 010.5 s, S5r rehearsal collect 1 062.9 s, rehearsal-check PASS, host-screen HOST_OK; evidence `docs/evidence/t9-v4-reduced-2026-12-17/`. **Accepted by the reviewer, round 36 A** (T9 rounds 26–35 done) | T9 README `:6`, `:17-18`, `:35-40`; plan `:1385-1392`, `:1397` |
| analysis code hash (Task 16) | `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c` at commit `bdacd38`; the same value at `dd90185` (release cut), `bdacd38` and `0c7124a` (unchanged since `b849cf9`) | Task 16 report `docs/evidence/task16-hash-s11-2026-12-18/task16-report.md:18`, `:98-101` (code branch, `3b177e6`, `e23b37e`) |
| S11 result | S11 has run; its stop points were handled as follows (not "S11 passed"): (1) `analysis_code_hash` `178c6d01…` at `bdacd38`, every `source_inventory_sha256` matches; (2) planning probabilities 1.00 / 1.00 (stop line 0.8); (3) W1–W3 reference design: `compare_reference` NOT met (W1 15, W2 21, W3 33 mismatched cells), H1 key cell INCONCLUSIVE by the completion floor (2 000 < 10 000), not the model, H4 7/8, 8/8, 8/8; (4) W1 signed design, 10 seeds: H1 key cell 7 PASS / 3 INCONCLUSIVE / 0 FAIL, L1 mean ≤ 0.75 no FAIL, H1 status 7 REJECTED / 3 UNDECIDED / 0 HOLDS; (5) WP signed design: H1, H2, H4 HOLD; A3 STOP 32/74 handled by the signed A3 record, option (i); (6) `mu_check` sample-size noise (300 seeds); G5 FAIL in W2, W3, WP (diagnostic); (7) not done: W2, W3 at the signed design; idle-Mac timings. Details §3.6 item 8 | (1)–(2) `687c502`; (3) `687c502`, `df4f2f5`; (4) `947836b`, `38f52d7`; (5) `687c502`, `efb6efa`, records `6f82d34`; (6) `6ace716`, `2cbb607`, `687c502` |

## 2. Lapsed items, stated (plan `:144`)

1. The G5 extra-seed collection (about 6.3 h, cap 8.2 h; sample-size `:847`) **lapsed** (R2 §1 item 6, `:26`). Seeds 127, 131,
   137 are the replacement seeds (clarification note line 1, `:17-24`).
2. The pod wait of at most 2 h after S6 for a G5 outcome (sample-size `:846`) **lapsed** (R2 `:26`). G5 is a reported diagnostic.
3. PB2 (per-chunk token timing) is **dropped** (clarification note line 4, `:32-34`).

## 3. Caps and expected cost (one table)

### 3.1 Rules

- **Stage cap** = max(signed cap of that stage, if any; 1.5 × expected), rounded **up** to 0.1 h. Hours bind. USD = hours × the
  day's rate, rounded **up** to 0.1 USD, so the USD limit is never reached before the hour limit (round 20 C.1 items 5 (1)–(2),
  plan `:693`; USD rounding accepted round 22 B (4), `:718`). "Worst-case expected" of L8.1 is read as the cost-model expected
  (a reading, stated as one).
- **L6 and L8.1** (clarification note line 5 `:35-37`; run-limits `:123`, `:137`): expected / cap ≤ 0.70 on every row.
- **Each campaign has its own cost approval** (round 20 C.1 item 5 (3)).
- **Qualify rows** follow the signed 12-block addendum §3 (`:69-79`). **Re-qualify rows**: one per planned campaign, equal to its
  qualify cap, inside the whole-rental cap, not in the expected cost (addendum §3 `:75-79`, §5 item 2 `:93-94`).
- **DEV and DEV-3B collect** use the L6 formula after `estimate` (§3.3).
- **Whole-rental cap = sum of the planned stage caps** (round 31 B.3, plan `:1242`; addendum §3). It is an operator rule, not a
  stage call: the operator stops and asks the researcher before the projected total passes it (`mr-caps.env:55-60` at `22ca519`).
- Seconds = hours × 3 600. Variables: `mr-caps.env` (code branch), sourced by the operator shell (sheet `:7`).

### 3.2 The cap table (at 2.19 USD/h)

| # | Stage call or cost approval | Variable | Expected h (source) | Cap h | `--max-seconds` | Cap USD | exp / cap |
|---|---|---|---|---|---|---|---|
| 1 | setup C1–C5 (operator rule) | — | 0.6 (sample-size `:882`) | 2.5 (signed `:318`) | — | 5.5 (signed) | 0.24 |
| 2 | DEV `stage --scope qualify` (12 blocks, both models) | `MR_DEV_QUALIFY_S/_USD` | 5.13 (2.6 `:883` + 2.53 addendum `:70`; addendum rounds to 5.1, `:71`) | **7.7** | 27 720 | 16.9 | 0.67 |
| 3 | DEV `stage --scope estimate` | `MR_DEV_ESTIMATE_S/_USD` | 3.25 (R1 §8 `:142`: pilot-2 2.65 + CAP-QUAL 0.60) | **4.9** (round 22 interim, `:718`) | 17 640 | 10.8 | 0.66 |
| 4 | DEV rehearsal (code cap) | `REHEARSAL_MAX_*` in `nvidia_rehearsal.py` | 1.98 (7 144.9 s; worst 3.43 h; rehearsal-cap record §1) | **5.17** (signed record §3 item 3) | 18 600 (code) | 11.5 (code; signed) | 0.38 |
| 5 | DEV cost approval → DEV main authorization | `MR_DEV_COST_S/_USD` = table value | 37.33 (derived: E1 2.17 + K01 7.18 + K02–K12 10.55 + K16 4.78 + OPEN-DEV 10.45, `:871`, + RHO020 2.20, R1 `:131`) | **max(56.0, L6 formula) ≤ 75.0** (§3.3) | 201 600 … 270 000 | 122.7 … 164.3 | 0.67 … 0.50 |
| 6 | DEV-3B `stage --scope qualify` (12 blocks, both models) | `MR_DEV3B_QUALIFY_S/_USD` | 5.13 (qualify runs both models in every normal qualify, `nvidia_qualification.py:3501-3511`, round 22 B (1)) | **7.7** | 27 720 | 16.9 | 0.67 |
| 7 | DEV-3B `stage --scope estimate` | `MR_DEV3B_ESTIMATE_S/_USD` | 0 – 3.25 (estimate calibrates only the models with runs, `nvidia_commands.py:4748-4749`; per-campaign figure not computed, §8 item 25) | **4.9** (round 22 interim) | 17 640 | 10.8 | ≤ 0.66 |
| 8 | DEV-3B cost approval → DEV-3B main authorization | `MR_DEV3B_COST_S/_USD` = table value | 12.82 (derived: CL-3B 7.72 + OPEN-DEV-3B 0.72, `:871`, + 2.03 + 1.34 + 0.64 + 0.37, R1 `:132-135`) | **max(19.3, L6 formula) ≤ 27.5** (§3.3) | 69 480 … 99 000 | 42.3 … 60.3 | 0.66 … 0.47 |
| 9 | DEV export and pre-FINAL gate (operator rule) | — | 0.5 (`:309`) | 2.0 (signed `:323`) | — | 4.4 (signed) | 0.25 |
| 9a | **R13 window, pod idle on the Mac critical path** (operator rule, round 38 item 5): copy + `verify-copy` + R12 pre-FINAL gate + R13 7B `fit-dev`, between DEV export (R10) and FINAL `init-campaign` (R16) | — | 0.6–1.0 (S11 measurement, `docs/evidence/s11-frozen-chain-2026-12/round-37-answer.md` 4(b), README §5; R13 7B `fit-dev` about 23–35 min) | **1.5** (1.5 × 1.0) | — | 3.3 (1.5 × 2.19 = 3.285, up) | 0.67 |
| 10 | FINAL `stage --scope qualify` (plain A/B/C + both `qualify --model`, 12 blocks) | `MR_FINAL_QUALIFY_S/_USD` | 6.45 (addendum `:71`) | **9.7** | 34 920 | 21.3 | 0.66 |
| 11 | FINAL cost approval → FINAL main authorization (E3 + E6 + E5) | `MR_FINAL_COST_S/_USD` | 67.7 (58.4 + 3.4 + 5.9, `:311`) | **101.6** (kept, round 31 B (1), `:1239`) | 365 760 | 222.6 | 0.67 |
| 12 | FINAL `stage --scope closing` (S6) | `MR_FINAL_CLOSING_S/_USD` | 1.2 (`:311`) | **1.8** | 6 480 | 4.0 | 0.67 |
| 13 | export reserve (FINAL export, copy, verify, terminate; operator rule) | — | 1.0 (`:312`) | 3.0 (signed `:326`) | — | 6.6 (signed) | 0.33 |
| 14 | DEV **re-qualify** (at most once, §6 item 20) | `MR_DEV_QUALIFY_S/_USD` | 0 (not in the expected cost) | **7.7** | 27 720 | 16.9 | — |
| 15 | DEV-3B **re-qualify** | `MR_DEV3B_QUALIFY_S/_USD` | 0 | **7.7** | 27 720 | 16.9 | — |
| 16 | FINAL **re-qualify** | `MR_FINAL_QUALIFY_S/_USD` | 0 | **9.7** | 34 920 | 21.3 | — |
| — | **Planned rows 1–13 and 9a** (DEV, DEV-3B collect at their ceilings) | | **141.1–147.4** (§3.4: signed 140.5–146.4 + row 9a 0.6–1.0) | **255.0** (derived: 253.47 + 1.5 = 254.97; was 253.5) | | 558.5 (255.0 × 2.19 = 558.45, up; was 555.2) | 0.58 |
| — | **Whole rental = rows 1–16 and 9a** (`MR_RENTAL_CAP_H`, `_USD`) | operator rule | **141.1–147.4** | **280.1** (derived: 253.47 + 1.5 + 25.1 = 280.07; **was 278.6**, signed addendum §3, superseded by row 9a if P1 is signed, §7 item 13) | — | **613.5** (280.1 × 2.19 = 613.42, up; was 610.2) | **0.53** (147.4 / 280.1) |

Row 9a overlaps row 9 in part: the S11 figure for row 9a counts the copy, `verify-copy` and R12 that row 9's 0.5 h also
covers, so the expected total counts up to about 0.5 h twice (conservative; derived). The exp/cap column of the two summary
rows uses the upper expected 147.4 h.

Contingent rows (not in the expected total and **not inside** the 280.1 h; each authorized by its own row; if one runs, the
operator projects the whole rental including it and stops and asks before the projection passes 280.1 h):

| # | Stage call or cost approval | Variable | Expected h (source) | Cap h | `--max-seconds` | Cap USD | exp / cap |
|---|---|---|---|---|---|---|---|
| C1 | replacement `stage --scope qualify` (7B; own self-qualification, Q38) | `MR_REPL_QUALIFY_S/_USD` | 4.93 (addendum `:72`) | **7.4** | 26 640 | 16.3 | 0.67 |
| C2 | replacement cost approval | `MR_REPL_COST_S/_USD` | 6.63 worst case, three RHO040 (plan `:299`) | **10.0** | 36 000 | 21.9 | 0.66 |
| C3 | top-up `stage --scope qualify` (both models; 7B only 4.93 → 7.4 h; 3B only 4.24 → 6.4 h) | `MR_TOPUP_QUALIFY_S/_USD` | 6.45 (addendum `:72`) | **9.7** | 34 920 | 21.3 | 0.66 |
| C4 | top-up cost approval | `MR_TOPUP_COST_S/_USD` (= ceiling) | cost-model time of the named runs (R14); ≤ 4.0 | **max(1.5 × named runs, 4.6 if the timing prior is used) ≤ 6.0** (F1, §3.3a item 2 of the round-31 draft; plan `:1239`) | ≤ 21 600 | ≤ 13.2 | 0.67 at 6.0 |
| C5, C6 | replacement / top-up **re-qualify** (its own qualify cap) | as C1 / C3 | 0 | 7.4 / 9.7 | as the row | as the row | — |

Sum of contingent rows C1–C4: 33.1 h (72.5 USD; derived); with C5–C6: 50.2 h (derived).

### 3.3 DEV and DEV-3B collect: the L6 cap after `estimate` (round 30 C, round 31 B.2)

Why: with the table values (DEV 56.0 h, DEV-3B 19.3 h) L6 (freeze refuses when ETA upper + warm-up + drain > 0.70 × the cost
approval) would refuse DEV under cost-model readings (i) and (iii) (ETA / limit 1.41 / 1.10) and DEV-3B under (i) (1.44)
(plan `:1203-1212`; `docs/evidence/qualify-host-noise-and-eta-2026-12-17/c-eta.md`).

1. Right after `estimate` (R5) and before `candidate-main` (R6), the operator runs
   `mr_checks.py l6-cap <estimate.json> <table_h> <ceiling_h> --timing-prior <prior> --campaign-config <config>`
   (`cf87ac0`; `mr_checks.py:325-335`): cap = max(table value, 1.02 × (`eta_estimate.upper_planning_seconds` + Σ expected
   warm-up + Σ expected drain) / 0.70), rounded up to 0.1 h.
2. **Ceilings: DEV 75.0 h, DEV-3B 27.5 h** (`mr_checks.L6_CEILING_H`, `:322`, `8f15f59`; round 31 B.2, plan `:1240`). Verdict
   `OK` (exit 0): the operator signs that cap (§6 item 21). `ABOVE_CEILING_ASK` (exit 3): stop and ask the researcher.
3. Main prediction, reading (iii) (pilot-2 λ̂ through `estimate_campaign_eta_from_probes`; plan `:1203-1209`): DEV ETA 31.43 h →
   cap 61.2 h; DEV-3B 9.37 h → table value 19.3 h (formula 16.2 h). Bound (i): DEV 74.5 h, DEV-3B 27.3 h (both under the
   ceilings). Derived with the warm-up + drain of plan `:1197` (DEV 10.515 h) and `:825` (DEV-3B 1.69 h). The real value is the
   pod's `estimate.json`.
4. FINAL, replacement and top-up have no `estimate` (refused), so L6 sees ETA = 0 and only warm-up + drain; it cannot refuse their
   caps (plan `:1210-1214`). Top-up with the timing prior: F1 (§8 item 19).
5. The whole-rental cap uses the ceilings (75.0, 27.5), so any `OK` cap fits inside it.

### 3.4 Expected time and cost of the whole rental

**140.5–146.4 h, about 308–321 USD at 2.19 USD/h** (12-block addendum §3 `:74`: the round-22 range 132.9–138.8 h + 3 × 2.53 h;
plan `:1284`), **plus row 9a 0.6–1.0 h (round 38 item 5): 141.1–147.4 h, about 309–323 USD (derived: 141.1 × 2.19 = 309.0,
147.4 × 2.19 = 322.8)**. The signed range is kept as the basis of the worked example of §5.2 and of §8 items 26, 34; row 9a adds
at most 1.0 h (2.2 USD) to them. Row sum of §3.2 rows 1–13 with DEV-3B estimate 3.25 h: 146.34 h (derived; the signed upper bound 146.4 rounds
138.8 + 7.6).

**Observation (derived, not a ruling):** the lower end 140.5 h drops DEV-3B's 2.6 h qualify and 3.25 h estimate (round 22 B (1)
range). Since qualify repeats in every campaign (round 22 B (1)(i)), only the DEV-3B estimate can drop, so the lower end is about
**143.1 h** (146.34 − 3.25). The range is kept as signed in the addendum; the checkpoint of §5.4 uses the per-row figures.

Not in the expected total (contingent): replacement and top-up (§3.2 C1–C6); host change: E0 + CAP-CAL requalification about
5 h, about 11 USD (sample-size `:550`); waiting for the researcher at a stop-and-ask point: 2.19 USD per hour of wait.

### 3.5 Superseded figures (history only; none is a current value)

Whole-rental cap 197.0 h (round 20) → 205.8 h (note A, round 20) → 208.2 h (round 22) → 260.0 h (round 30 draft) → 242.1 h
(round 31) → 253.5 h (round 31 A.1, before the re-qualify rows) → 278.6 h (round 32 A.4, signed addendum §3) → **280.1 h** (round 38 item 5, row 9a; 610.2 → 613.5 USD; planned rows 253.5 →
255.0 h, 555.2 → 558.5 USD). Expected
131.3 h → 132.9–138.8 h → 140.5–146.4 h → **141.1–147.4 h** (with row 9a). Qualify caps 3.9 h / 5.9 h → **7.7 h / 9.7 h**. L6 ceilings 87.5 / 32.9 h (round 30
draft) → **75.0 / 27.5 h**. Top-up pre-authorization 11.9 h → rows C3 + C4.

### 3.6 TO BE MEASURED (no source figure exists)

1. **S11** (Plan D Task 16, as corrected in `cd43104`): run on the Mac (W1 `gates`, W2, W3 at the reference design, WP at the
   signed design, A3, `source_inventory_sha256`; bundle `docs/evidence/s11-frozen-chain-2026-12/`, `687c502`), plus W1 at the
   signed design (`947836b`, `38f52d7`). Result: item 8. Not done: W2, W3 at the signed design.
2. **Gap 1/6B TRAIN-only report, §1.4 TOST at B = 2 000, on the main DEV rows:** projection 8–11 h with `--workers 8`, not
   measured (sheet E.3 `:352`). Comes from the real run on the Mac during FINAL.
3. **Server start and preflight time per campaign** (not priced, plan `:290`): from the DEV, DEV-3B and FINAL ledgers.
4. **Top-up run time** for the named cells: from the cost model once the selection file exists (R14).
5. **The estimator ETA and the L6 share** per campaign: from each `estimate.json` (§3.3) and `freeze`.
6. **The Runpod balance before the rental and the A100 SXM price of the day:** read just before "go" (§5.5).
7. **Mac-side `wp5-attest` G3/G6 and `fit-dev` times at main size:** `wp5-attest` G3/G6 world tree only (62 s, 64 s; sheet E.3
   `:347-349`). **`fit-dev` 7B measured in S11** (`docs/evidence/s11-frozen-chain-2026-12/`, commit `687c502`, README §5
   runtime table; CPU shared with other jobs, so upper estimates for an idle Mac): WP signed design 2 062 s, W2 1 010 s, W3
   326 s, W1 179 s; R13 at the signed size about 23–35 min (round-37 answer 4(b)). The earlier 230 s (world tree, sheet E.3
   `:346`) is superseded. Critical-path window (R10 → R16): 0.6–1.0 h, row 9a. Not measured on real DEV data.
8. **Analysis code hash:** `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c` at `bdacd38` (Task 16; equal at
   `dd90185`, `bdacd38`, `0c7124a`; evidence `docs/evidence/task16-hash-s11-2026-12-18/`, commits `3b177e6`, `e23b37e`). The
   image digest, template, release and T9 result are filled (§1).
   S11 has run; its stop points were handled as follows (not "S11 passed"):
   (1) `analysis_code_hash` `178c6d01…` at `bdacd38`; every `source_inventory_sha256` matches (`687c502`).
   (2) The two planning probabilities 1.00 / 1.00, stop line 0.8 (`687c502`).
   (3) Reference worlds W1–W3 at the reference design: `compare_reference` NOT met (mismatched cells W1 15, W2 21, W3 33); the
       H1 key cell INCONCLUSIVE because of the chain's completion floor (2 000 per E3 run < 10 000 at 0.92), not the model; H4
       matched 7/8, 8/8, 8/8 (`687c502`, `df4f2f5`).
   (4) W1 at the signed design, 10 world seeds: H1 key cell 7 PASS / 3 INCONCLUSIVE / 0 FAIL; L1 mean at loads ≤ 0.75 no
       FAIL; H1 status 7 REJECTED / 3 UNDECIDED / 0 HOLDS (`947836b`, `38f52d7`; §8 item 42).
   (5) WP at the signed design: H1 HOLDS, H2 HOLDS, H4 HOLDS; A3 STOP 32/74 rows, handled by the record of 2026-12-19, option
       (i), SIGNED (`687c502`, `efb6efa`, records `6f82d34`; §8 item 44).
   (6) `mu_check`: sample-size noise (300 seeds) (`6ace716`, `2cbb607`; §8 item 41). G5: FAIL in W2, W3, WP (diagnostic only).
   (7) Not done: W2 and W3 at the signed design; timings on an idle Mac.
9. **DEV rehearsal on the A100:** expected 7 144.9 s, worst 12 336.9 s (rehearsal-cap record §1; cost model). Measured only on
   the CPU pod with the fake engine (S5r collect 1 062.9 s, T9 README `:37`).
10. **12-block qualify on an A100:** measured only on the CPU pod (fake engine): main7b 910 s, external3b 916 s (T9 README `:36`).
    The A100 figures in §3.2 are pilot-2 times scaled by the block count (§8 item 21).

## 4. Continue / stop rules (restated; signed sources)

| # | Event | Rule | Who decides | Source |
|---|---|---|---|---|
| 4.1 | capacity replicates differ, d > 0.05 (`CAPACITY_REPLICATES_DISAGREE`), at the DEV opening or at FINAL start | the report stops before DEADLINE-CAL (DEV) or that model's FINAL block is not collected (FINAL); reported | DEV: researcher (stop and ask); FINAL: rule (go on with the other model) | R1 §2 `:18`; sheet C `:213` |
| 4.2 | d > 0.03 | the next qualification size is 3 200 instead of 1 600 | rule (code) | R1 §2 `:18` |
| 4.3 | FINAL-start / DEV-opening capacity ratio outside 1 ± 0.05 | stop before that model's FINAL block; report; go on with the other model | rule | R1 §9 item 4 `:158`; sheet C `:213` |
| 4.4 | top-up or replacement start ratio outside 1 ± 0.05 | that model's top-up / the replacement is not collected; reported | rule | clarification note line 7 `:45`; sheet A.4 `:95`, B.4 `:165` |
| 4.5 | unsealed admission receipt at the first server stop at qualify | the campaign stops before DEV | researcher | sample-size 6D.12 item 3 `:841` |
| 4.6 | a run fails with a class B or C reason | the harness runs the L4 checks itself; all pass → continue; any fails → campaign PARTIAL | rule (code); PARTIAL → researcher | run-limits L4 `:89-101` |
| 4.7 | 3 consecutive failed runs | campaign PARTIAL (circuit breaker) | researcher | run-limits `:101` |
| 4.8 | budget exhaustion, signal, client disconnect, fingerprint change, failed server start | stop at once | researcher | run-limits `:100` |
| 4.9 | a run failed **before** measurement with `WARMUP_TIMEOUT` | rerun once at the end of the same campaign, same seed (L5); the code reruns only `WARMUP_TIMEOUT` (`nvidia_campaign.py:284-285`) | rule (code) | run-limits L5 `:107-113` |
| 4.10 | a run failed **after** measurement started | never rerun; reported FAILED/PARTIAL | rule | run-limits `:112` |
| 4.11 | a measured request reaches 300 s | **unconfirmed stop** (watchdog D6 fires before the 300 s client timeout); ledger PARTIAL `BUDGET_CEILING_EXCEEDED` + `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`; not budget exhaustion | §6 items 3–6 | plan item 50 (c)(1) `:371`; FEWER addendum 2 `:5` |
| 4.12 | a lost run, by split | SELECTION: replaced only on `CLIENT_TIMEOUT_CONFIRMED_STOP`; else FEWER_SELECTION_RUNS; TRAIN: top-up seed 113; FINAL: never replaced | rule | R1 §6.1 `:115-117`; addendum 2 `:9-11` |
| 4.13 | a stage over its cap only at its final check | keeps its result; the overrun is recorded; the next authorization must cover it | researcher | run-limits L8.3 `:139` |
| 4.14 | a stage cut by its cap mid-way | nothing resumes without a new authorization, which is a new signature | researcher | U7 `:125-126`; run-limits L8.1 `:137` |
| 4.15 | host change (pod lost) | requalification within 5 % of the DEV λ̂_cap; affected verdicts marked (S7); **a host change always needs a new "go"** with the price | researcher | sample-size 6D.9 `:757-760`; round 20 C.1 item 11 |
| 4.16 | FINAL progress | every 3 h one line from the spool listing only; no FINAL vLLM log, drain file or bundle content is opened | rule | 6D.12 item 5 `:851-852` |
| 4.17 | spool | pull about every 2 h by the timed loop (§10a); **no unit pulled for 12 h of collection → floor action** | rule | 6D.12 item 1 `:821-830`; `mr_checks.py:26` |
| 4.18 | `MU_HAT_USED_HAS_NULL` at the 7B `fit-dev` | **7B:** stop before FINAL `init-campaign` and ask one question: collect FINAL anyway (L1 / L1-const `NOT_EVALUATED_NO_MU_HAT`, H1 / H4 `NOT_EVALUATED`) or return the pod. **3B:** reported only (its `fit-dev` runs after FINAL) | researcher (7B only) | plan Q33 (f) `:255`; sheet C.1 `:218-228` |
| 4.19 | admission-evidence defects after an export | `stop-owned`, export once more to a new destination, check again; still defects → stop and ask before the pod is returned | rule, then researcher | plan item 54 `:399`; sheet E.1 item 6 `:303-311` |
| 4.20 | Gap 1/6B §1.5 `STOP_AND_ASK_BEFORE_FREEZE` | ask before `freeze` | researcher | sheet E.2 `:335` |
| 4.21 | any `wp5-contract` refusal; a μ̂ check at freeze that disagrees with fit-dev | stop and report; nothing edited by hand | researcher | sheet C.2 `:243`, C.3 `:253` |
| 4.22 | `QUALIFY_NOT_AFTER_LATEST_RESTART` at a FINAL, top-up or replacement collect | run that model's `qualify --model` again, then collect | rule | sheet C `:212`, A.4 `:96`, B.4 `:166` |
| 4.23 | `BA_FIDELITY_OUT_OF_BOUNDS_*` at a qualify (DEV before any data included) | one re-qualify (whole 12-block procedure, not pooled); a second refusal in the same campaign: stop and ask | operator once (§6 item 20), then researcher | 12-block addendum §1 item 2 `:25-30`; sheet H `:453-465` |
| 4.24 | `l6-cap` verdict `ABOVE_CEILING_ASK` | stop before `candidate-main` and ask | researcher | §3.3; `mr_checks.py:325-335` |
| 4.25 | post-DEV cost checkpoint: actual / expected > 1.3 for DEV or DEV-3B | stop before FINAL `init-campaign` and ask | researcher | §5.4 (round 20 C.2 (2)) |
| 4.26 | projected whole rental would pass 280.1 h (row 9a included; was 278.6 h) | stop and ask | researcher | §3.1; `mr-caps.env:55-60` |

## 5. Money: balance, top-ups, checkpoint, price

### 5.1 Signed levels (unchanged by this record)

| Item | Value | Source |
|---|---|---|
| **minimum balance at pod creation** | **≥ 79 USD** (`mr-mac.sh creation <usd>`) | §6C `:526`; `mr_checks.py:21` |
| level not to fall below during the rental | 53 USD; reads every 3 h | §6C `:527` |
| alert | first read below about 60 USD | 6D.9 `:754`; `mr_checks.py:22` |
| floor action | first read at or below about 33 USD: stop at the end of the current run, export, copy | 6D.9 `:755`; `mr_checks.py:23` |
| floor | 26 USD | §6C `:528` |
| missed read | gap since the last read above 3 h → the floor action applies at **26 + 2.19 × (hours since the last read) USD** | 6D.9 `:781`; 6D.12 item 2 `:836`; `mr_checks.py:24-25` |
| auto-pay | not enabled; top-ups by hand | appended note `:996-1001` |
| second channel | Runpod low-balance e-mail at 53 USD (researcher's console action) | appended note `:1001` |
| Mac awake | `caffeinate -ims` plus the app's keep-awake, on mains power | 6D.9 `:776-780` |
| why it matters | at 0 USD running pods stop; a pod without a network volume is **terminated with its data unrecoverable**; the main pod has no network volume | §6C point 2 `:547` |

15.8 USD is needed to finish safely from the moment the floor action starts (§6C point 4 `:549`). The researcher's request of
2026-12-15 to lower the stop to 10 USD was not adopted (round 20 C.1 item 2).

### 5.2 Top-up formula and schedule (round 20 C.1 item 2, plan `:693`; rounding accepted round 22 B (3), `:718`)

1. **Up to about hour 84:** top up 53 USD about every 24 h, as §6C (before creation, then about 12, 36, 60, 84 h; `:534-538`).
2. **From about hour 84**, each top-up (about every 24 h) is

   `top-up = min(53, ceil_5(R × rate × 1.1 + 33 − B))`; **none if the value inside is ≤ 0**,

   R = expected remaining hours (the §3.2 expected of every stage not yet done; after DEV, the re-projection of §5.4), rate = the
   day's price, B = the balance just read.
3. **The operator prints the formula with each balance read** (every 3 h, `mr-mac.sh balance <usd>`): time since pod creation,
   B, R, rate, the value, and the top-up due at the next top-up time (or "none"). The top-up is the researcher's console action.
4. M1 / M2 milestone top-ups: dropped (round 20).

**Worked example (derived; §6C arithmetic: B ≈ 52.5 USD before the 84 h top-up, −52.56 USD per 24 h at 2.19 USD/h):**

| Time | 140.5 h basis: B, R, value → top-up | 146.4 h basis: B, R, value → top-up |
|---|---|---|
| ≈ 84 h | 52.5, 56.5, 116.6 → **53** | 52.5, 62.4, 130.8 → **53** |
| ≈ 108 h | 52.9, 32.5, 58.4 → **53** | 52.9, 38.4, 72.6 → **53** |
| ≈ 132 h | 53.4, 8.5, 0.1 → **5** | 53.4, 14.4, 14.3 → **15** |
| at the expected end | ≈ 39.8 | ≈ 36.8 |

On both bases the 60 USD alert fires after the 132 h top-up and the 33 USD floor action is not reached before the expected end.
Leftover credit stays for the next rental (it cannot be withdrawn, 6D.12 `:835`).

**Worst case, stated:** the worst-case spend is the whole-rental cap, 613.5 USD (§3.2, with row 9a; 610.2 USD in the signed addendum); the schedule above covers the
expected 308–321 USD. A longer rental is covered only by further top-ups by formula (R grows) and the checkpoints of §5.4 and
4.26.

### 5.3 Minimum balance before creation (R0)

The balance read just before "go" must be **≥ 79 USD** (§5.1; `mr-mac.sh creation`). With 79 USD the pod runs about 12 h before
the first scheduled top-up brings it back up (§6C). Below 79: no "go".

### 5.4 Cost checkpoint after DEV (round 20 C.2 (2), plan `:695`)

Before FINAL `init-campaign` (§10 R16), the operator reports in chat actual vs expected hours of DEV and of DEV-3B. The ratio is
taken on collect: main-authorization elapsed seconds in each campaign's `manifest/budget-usage.json` against §3.2 rows 5 and 8
(37.33 h and 12.82 h); qualify, estimate and rehearsal actuals are reported beside it. FINAL is re-projected as FINAL expected
(§3.2 rows 10–13: 6.45 + 67.7 + 1.2 + 1.0 = **76.35 h**, derived) × the larger of the two collect ratios. **If actual / expected
> 1.3 for DEV or DEV-3B: stop and ask before FINAL init.** Otherwise continue; R of §5.2 is then the re-projection.

### 5.5 Price re-read just before "go" (R0 → R1)

Right before the researcher's "go", the operator reads in one turn: the Secure A100 SXM 80 GB price, the stock, and the balance
(Runpod MCP), and posts them. The "go" names the price and the balance. **Rule of P1:** if the price is not 2.19 USD/h, every
USD cap of §3.2 is recomputed as hours × that price rounded up to 0.1 USD and printed before the first stage call; hours do not
change; the USD values in `mr-caps.env` are at 2.19 USD/h only (§8 item 29). The researcher may decline the "go" at that price.

## 6. Pre-authorized decisions (operator session; each takes effect only with the researcher's signature of this record)

**Signing rule (round 33 A.2, 2026-12-17; records `fc169a0`).** No pre-authorization below covers a signature of a record. P1,
every Category B record and every addendum to a signed record is signed only when the researcher names that document in his own
words in chat; a general delegation ("duyệt giúp tôi", "làm hết") is recorded as history, never as a signature.

### 6.1 What the operator session may do and sign without asking

1. **Continue after a failed run** when the harness's own L4 checks pass. Run-limits L4 `:89-99`.
2. **Rerun once a `WARMUP_TIMEOUT` failure** at the end of the same campaign (L5; automatic, no other reason). Run-limits L5
   `:107-113`.
3. **Unconfirmed stop, self-resolve once per campaign** (FINAL included, round 20 C.1 item 1) when every U2 check passes
   (U2 `:51-71`) and the campaign has no resolution record yet. Plan round 12 `:378`, `:380`, round 13 `:384`; sheet F `:363-377`.
4. **"Once per campaign" by counting records** (`manifest/unconfirmed-stop-resolutions/*.json` and
   `manifest/unconfirmed-stop-resolution.json`): 0 → item 3; ≥ 1 → stop and wait. Plan item 53 (1) `:398`; sheet F `:368-372`.
5. **Immediate notice** of every unconfirmed stop and self-resolve, with reason, run id and the record's SHA-256. Plan `:378`.
6. **Stop and wait** (no self-resolve) when the resolve refuses, the reason is not `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`,
   or a second unconfirmed stop occurs in the same campaign. A cut FINAL run stays PARTIAL, never replaced (R1 §6.1 (c)).
7. **Lost runs follow the rule** (§4.12), never operator choice. Plan item 50 (b) `:371`.
8. **Replacement campaign** (sheet A) on a `CLIENT_TIMEOUT_CONFIRMED_STOP` loss: tool-chosen order, seeds 127 → 131 → 137, full
   self-qualification, within rows C1–C2 (expected never to run, §7 item 1). Plan Q35 `:283`, Q38 `:299`.
9. **Top-up campaign** (sheet B) when the pre-FINAL gate names a failed cell: one round, seed 113, selection with exactly the named
   cells, within rows C3–C4 (qualify ≤ 9.7 h; cost approval = max(1.5 × named runs, 4.6 h with the prior) ≤ 6.0 h). Above
   that: ask. R1 §6.1 (b) `:116`; clarification note lines 2, 7.
10. **Per-model FINAL blocks** without the researcher present: `qualify --model` then `collect --model`, 7B then 3B; a stopped
    model's block is skipped. Plan Q19 `:204`; sheet C `:169-216`.
11. **Re-qualify after a restart** (`QUALIFY_NOT_AFTER_LATEST_RESTART`). Sheet C `:212`.
12. **Admission defects:** one `stop-owned` + re-export per campaign, then check again. Sheet E.1 item 6 `:309-311`.
13. **Floor action** at the first read ≤ about 33 USD, under the missed-read formula, or after 12 h without a pulled unit:
    `mr-mac.sh stop-after-run "<reason>"`, let the run end, `stop-owned`, export, copy, verify. 6D.9 `:755`, `:781`.
14. **Gap 1/6B TRAIN-only report** started in the background on the Mac when the 7B TRAIN set is final; the 7B `freeze` waits
    for its §1.5 line; `evaluate` waits for the report (round 20 C.1 item 10). Sheet E.1 item 5 `:295-301`.
15. **G5 is a diagnostic:** no extra collection, no pod wait (§2).
16. **Signing within the cap table** (round 20 C.1 item 3): stage authorizations (`p1_sign_auth`), cost approvals
    (`operator-cost-approval.json` `approved_by`), `human-approvals.json` (`p1_sign_approvals`) and closing authorizations, each
    within §3.2 (the row's `--max-seconds` / `--max-usd` / `max_seconds` / `max_usd` at the day's rate). Each signing is reported
    in chat at once with the signed file's SHA-256. Signer string: §6.3.
17. **Pod deletion** (round 20 C.1 item 4): terminate the pod without asking when §10 R21 passes in full (`mr-mac.sh delete-check`
    exit 0) **and** the pod log bundle is on the Mac with matching SHA-256. Otherwise the deletion waits for the researcher.
    Round 22 B (6): the researcher's signature of P1 decides this item (he signs it as written, or strikes it and keeps deletion
    as his own step).
    **Researcher's choice (round 40 A.6, 2026-12-19): KEEP** (his word in chat: "giữ").
18. **DEV rehearsal** (round 20 C.0): DEV (7B) only, the round-20 set, code cap 18 600 s / 11.5 USD; pass → continue without
    asking; fail → stop and ask. Sheet D.1 `:383-411`.
19. **Cost checkpoint after DEV** (§5.4): continue only if both collect ratios are ≤ 1.3.
20. **One re-qualify per campaign** after `BA_FIDELITY_OUT_OF_BOUNDS_*` (DEV before any data included): `mr-mac.sh requalify
    <reason>`, sign the new qualify authorization with the campaign's qualify cap (§3.2 rows 14–16, C5–C6), run the whole 12-block
    qualify again, then `host-screen`; both reports kept. A second refusal: stop and ask. **Source: signed 12-block addendum §1
    item 2 (`:25-30`).**
21. **Sign the DEV / DEV-3B collect cost approval at the `l6-cap` value** when the verdict is `OK` (≤ 75.0 h / 27.5 h); above:
    stop and ask. Source: round 30 C, round 31 B.2 (plan `:1193-1199`, `:1240`); **rule of P1**.
22. **Run `mr-mac.sh host-screen` after every qualify and record its verdict as description only**; no verdict stops a step.
    Source: signed 12-block addendum §1 item 3 (`:31-32`); `mr-mac.sh:154-163`.
23. **Copy the timing prior** with `mr-mac.sh push-prior` (SHA-256 `e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7`
    checked on the Mac and on the pod; any other line is a stop) and use it for DEV and DEV-3B `candidate-main` and `freeze`.
    Source: run-limits operator addendum 2026-11-25 §3 (signed run-limits procedure); round 24 B.1 (plan `:796`, `:804`);
    `mr-mac.sh:49`, `:134-148`; **rule of P1** for the copy step.

### 6.2 What is not delegated (the researcher only)

1. Signing **this record (P1)**, every **Category B record**, every addendum to a signed record, and the **WP5 re-sign record**
   (§10 R25).
2. The **"go" that creates a pod** (§10 R1), with the price and balance read then (§5.5).
3. **Every top-up** (console action, §5.2).
4. **A host change** after losing a pod (§4.15): a new "go".
5. **Any cap above §3.2**: an `l6-cap` above its ceiling (§3.3), a top-up above rows C3–C4, a second re-qualify in a campaign,
   a resume after a stage was cut by its cap (§4.14), a projected whole rental above 280.1 h (§3.2).
6. The decisions at the stop-and-ask points of §4 (4.1 DEV, 4.5, 4.7, 4.8, 4.14, 4.18, 4.19, 4.20, 4.21, 4.23 second refusal,
   4.24, 4.25, 4.26) and §6.1 item 6.
7. The **`supervisor_approval`** sentence (§6.3).

### 6.3 Signer string and what the code binds to it (round 20 C.1 item 3; accepted round 22 B (5))

**Pilot 2 used, verbatim:** "Claude Code, delegated by Nguyen Quang Tuan (quangtuanitmo18), chat 2026-12-03; reviewer approval
reported by the researcher" (`docs/evidence/pilot2-rental-2026-12-04/README.md:50`; `p2-lib.sh:13-15`). The delegation erratum
(`docs/decisions/2026-12-04-paper1-pilot2-delegation-erratum.md:27-29`) corrects its meaning and leaves the signed files as
written.

**Main rental (accepted, round 22 B (5)):** `MR_OPERATOR` = "Claude Code, operator session pre-authorized by Nguyen Quang Tuan
(quangtuanitmo18) in docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md". The same string goes into
`authorized_by`, `approved_by` and `resolve-unconfirmed-stop --operator`. The signer of this record is "Nguyen Quang Tuan
(quangtuanitmo18)" (§11). `human-approvals.json` needs two non-empty statements. Researcher statement: "Pre-authorized by
Nguyen Quang Tuan (quangtuanitmo18) in P1 (2026-12-15); signed by Claude Code within the P1 cap table".

`supervisor_approval` (written by the researcher himself, truthfully; Claude Code drafts no wording; the operator copies the line
below verbatim into every `human-approvals.json`):

> "Báo cáo tiến độ ngày 2026-12-18 (mô hình L0, L1-const, L1, M3 và kế hoạch đo trên NVIDIA A100) đã được gửi thầy V. A. Bogatyrev; thầy đã trả lời đồng ý cho tiếp tục thực hiện (ý thầy: 'làm đi'). Thầy chưa xem văn bản P1 và bảng trần chi phí; đợt đo do nghiên cứu sinh tự quyết định và tự chi trả."

**Correction 2026-12-20 (after the signature; reviewer note of 2026-12-19/20, researcher's choice in chat: "cách 2, thuê đi"):** the
line above replaces the signed line, which still held two unfilled placeholders and must not enter the campaign records.
Signed line, kept as history: "Báo cáo tiến độ ngày 2026-12-18 (mô hình L0, L1-const, L1, M3 và kế hoạch đo trên NVIDIA A100) đã được gửi thầy V. A. Bogatyrev ngày [ngày gửi]. Ngày [ngày trả lời] thầy trả lời đồng ý cho tiếp tục thực hiện (ý thầy: 'làm đi'). Thầy chưa xem văn bản P1 và bảng trần chi phí; đợt đo do nghiên cứu sinh tự quyết định và tự chi trả."

(Provided by the researcher in chat 2026-12-19, copied verbatim (round 40 A.5). The two bracketed dates are his own text; asked
for the dates, he answered "oke làm đi ko cần hỏi nữa thầy duyệt rồi", so the sentence is kept exactly as given.)

**What the code binds to the string (read from code at `d49d74a`, not run):**

| File (signer field) | Written by | What the code checks | Where the string ends up |
|---|---|---|---|
| stage, closing and main authorization (`authorized_by`) | `p1_sign_auth`, `docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh:19-37` | `validate_authorization` (`src/paper1/nvidia_evidence.py:109-196`) does **not read `authorized_by`** | the payload's canonical SHA-256 (`:178`, `:185-186`); the ledger's `authorized_ceiling` (`nvidia_campaign.py:640`, `:992`) |
| `operator-cost-approval.json` (`approved_by`) | operator session (pilot guide `:355-357`) | non-empty (`prepare-operator-inputs.py:612-614`) | `cost_approved_by` in `approvals.request.json` (`:675`) |
| `human-approvals.json` (`researcher_approval`, `supervisor_approval`) | `p1_sign_approvals` (sign helpers `:38-57`) | both non-empty (`nvidia_evidence.py:439-444`) | hashed (`approvals_sha256`, `:451-454`) |
| unconfirmed-stop resolution record (`operator`) | `paper1ctl resolve-unconfirmed-stop --operator` (`nvidia_commands.py:268`) | none beyond being given | stored (`nvidia_campaign.py:2711`) |

The code binds the string by content digest and storage only; who signed is shown by the string and the chat report of each
SHA-256 (§6.1 item 16).

## 7. Deviations (each one line; the researcher's signature of P1 confirms them)

1. **The record 1 §6.1 (a) replacement rule cannot trigger with this harness:** `CLIENT_TIMEOUT_CONFIRMED_STOP` is not reachable
   because the 300 s watchdog fires before the 300 s client read timeout. Plan item 50 (c)(2) `:371`; round 30 A.
2. **G2 addendum §5, first deviation:** "through FROZEN_WP5" is shown by the world ELIGIBLE run, not by R2 on T3 data. Plan Q47 (3) `:338`.
3. **G2 addendum §5, second deviation:** the replacement path is shown only by installed-layout probes and unit tests. Plan
   item 50 (c)(3) `:371`.
4. **Replacement price:** record 1's "≤ about 1 h" is replaced by the cost-model figures (qualify 4.93 h at 12 blocks; 0.47–1.06 h
   per run; worst case 6.63 h). Plan Q38 `:299`; addendum `:72`.
5. **FINAL qualification time:** R1 §8's 1.20 h (`:137`) becomes 6.45 h (A/B/C once + repeats, 12 blocks). Clarification note
   line 6 `:42`; addendum `:71`.
6. **Gap 1/6B §1.5 cap-invariance check is NOT_APPLICABLE in v4** (no prompt runs under two caps at concurrency 1). Plan `:384`, `:388`.
7. **6B-2 NOT_COMPUTABLE (conditional)** if the v4 raw evidence lacks `mean_itl_ms` (expected computable). Plan `:384`, `:388`.
8. **§6C top-up table:** from about hour 84 each top-up follows §5.2 instead of a fixed 53 USD; levels unchanged.
9. **Stage caps:** the §6A.6 caps for DEV collect (56.7 h, `:322`), FINAL collect (89.6 h, `:325`), top-ups (6.0 h, `:324`),
   qualify (5.2 h, `:319`), estimate (5.3 h, `:320`) and the whole rental (174.6 h, `:327`) are replaced by §3.2 under
   clarification note line 5 (`:35-37`).
10. **Mac stand-in for the GPU-process probe** in R2's `resolve-unconfirmed-stop`. Plan item 58 `:419`.
11. **Rehearsal set:** the main rental uses the round-20 rule (first run of each stage family + L7 runs), DEV (7B) only, instead
    of the four pilot cells of the rehearsal note 2026-11-20 §9.4. Plan `:684-690`.
12. **12 blocks per cell and one re-qualify** amend the source design's six-block gate and its "no extra block … after results
    are inspected" (`docs/specs/2026-09-27-mac-engine-event-overhead-design.md:127`); post-hoc, stated and signed in the 12-block
    addendum §2 (`:62-65`). Thresholds and confidence level unchanged.
13. **P1 replaces the whole-rental cap 278.6 h (610.2 USD) of the 12-block addendum §3 with 280.1 h (613.5 USD) because row 9a
    (R13, 1.5 h) is added; the signed addendum is not edited.** No stage cap changes. Code branch: `mr-caps.env`
    `MR_RENTAL_CAP_H=280.1`, `MR_RENTAL_CAP_USD=613.5` and `tests/test_main_rental_caps.py` at commit `22ca519` (`mr-caps.env`
    SHA-256 `52dd8df13fe2dd2590d7a421e9527e779dfe06d7d474123cc4106676539e2bd6`); its commit message says it takes effect when
    P1 is signed and is reverted if P1 is not signed (round 38 item 5; round 39).

## 8. Risks and gaps (rounds 20–39; one line each: consequence → operator action)

1. **ELIGIBLE branch on pod-format data first runs on the real DEV** (plan Q47 (4) `:338`) → a `wp5-contract`/`freeze` defect
   shows after the pod is returned, before FINAL is opened → stop and report; fixable as Category A.
2. **GPU-process probe:** runs for real at every preflight; the resolve logic that uses it runs for real only on an unconfirmed stop
   (stub at T9) (round 20 C.1 item 13) → no extra step.
3. **A request reaching 300 s halts the campaign (D6 watchdog)**; P(≥ 1) ≤ 22 % per 2 200-attempt run, ≤ 73 % per 11 366-attempt
   run at the rule-of-three bound (R1 `:104`) → one self-resolve per campaign (§6.1 item 3); a second stop waits for the researcher
   at 2.19 USD/h.
4. **Balance reads depend on the Mac and the session** (6D.9 `:776`) → a missed floor can terminate the pod and lose unpulled data
   (bounded by the spool to about 5 h, 6D.12 `:830`) → reads every 3 h; low-balance e-mail at 53 USD; §10c.
5. **TRAIN-only report may outlast FINAL** (8–11 h projected) → delays `evaluate`, not the pod → wait (R29).
6. **L6 at freeze is a weak check** (ETA understates about 7.8 ×, sample-size `:897`) → the caps and L8 in-stage checks bind → none.
7. **Cost figures are cost-model, not measured**; warm-up is a large unpriced-risk term (R2 run 4 README `:14`) → §5.4 checkpoint.
8. **G6 INCONCLUSIVE exists in code, not in the signed gate note** (item 70) → never the deciding gate → none (tests `1bfca70`).
9. **A host change** costs about 5 h / 11 USD and marks the 0.85/0.92 verdicts (6D.9 `:757-760`) → new "go" (§6.2 item 4).
10. **Storage type is a measurement condition** (N7; pilot guide C4b `:275-279`) → wrong storage: stop before qualify.
11. **`MU_HAT_USED_HAS_NULL` at every c at tiny size** (R2 run 4 README `:85`) → FINAL may wait for the researcher, pod idle → §4.18.
12. **§1.5 timing:** the 7B freeze waits for the §1.5 line, after the pod is returned → no pod cost.
13. **Dependence on the operator session for about 146 h** (round 20 C.2 (1)) → if the session stops, nothing reads the balance or
    decides, the pod keeps billing → spool loop without the session (§10a), hand-over note (§10b), researcher's steps (§10c).
14. **G3 is stricter than WP5 §3** (gate-readings note G3-1 `:17`): one SELECTION replication outside the support fails G3 for the
    whole model → UNSUPPORTED branch, M3 not frozen, no re-sign record → follow sheet C.2 UNSUPPORTED branch.
15. **Second copy:** until the researcher copies every campaign to a second disk (within 24 h of deletion, R22a), the Mac holds the
    only full copy → researcher's step.
16. **The replacement campaign has never run end to end**; as coded very likely unreachable (round 26 D, round 30 A) → if it ever
    runs, its first run is on the A100; stop on any refusal.
17. **The qualify B/A gate is a production gate and can refuse on the A100** (round 27 D.3). At 12 blocks, on a pilot-2-like host:
    about 6–29 % refusal per qualify; with one re-qualify about 0.4–8 % per campaign that it stops and asks; rental-1-like host 0
    (addendum §2 `:55-59`) → §6.1 item 20, then stop and ask.
18. **Three S9 tests ran only under amd64 emulation** (round 30 A) → accepted with T9.
19. **F1: a top-up with the timing prior needs a cost approval ≥ 4.6 h** (freeze sums warm-up + drain over the whole config table,
    `nvidia_commands.py:8573`; read from code, not run) → row C4 = max(1.5 × named runs, 4.6 h) ≤ 6.0 h.
20. **Grep reproducibility** (round 32 C): an unguarded grep printed a P1A unit-id prefix and tokenizer lines on 2026-12-17 (used in
    nothing) → every grep excludes `release-assets-*`, workload folders and `*.jsonl` (CLAUDE.md guardrail 7).
21. **12-block qualify times on an A100 are inferred** (round 35 B.4): DEV-3B, top-up, FINAL and replacement from pilot 2 scaled by
    the block count; measured with 12 blocks only on the CPU pod with the fake engine (main7b 910 s, external3b 916 s, T9 README
    `:36`) → the 1.5 × caps and the re-qualify rows absorb that margin; beyond it `BudgetExceededError` refuses → stop and ask.
22. **DEV-3B freeze with the pilot-2 timing prior has run on no image** (round 36 A; T9 README `:95`) → it uses the same
    `freeze --timing-prior` path as DEV, which ran → at R9 read `feasibility-report.json` (`timing` = `TIMING_PRIOR`); any other
    value or `NO_TIMING_PRIOR`: stop.
23. **The hard-cap kill path has not run** (round 36 A; T9 README `:107`) → a stage reaching its cap is first seen on the A100 →
    never restart over a cap (§4.14); report and ask.
24. **No real GPU, no real vLLM in any v4 rehearsal** (round 36 A; T9 README `:107`) → all v4 evidence is engineering evidence →
    the first A100 qualify, estimate and rehearsal are watched step by step (R4–R7).
25. **Estimate caps 4.9 h are interim** (round 22 B (1)(iii)): the per-campaign estimate table was never computed → DEV-3B estimate
    may be shorter than 3.25 h; the cap only bounds it → none; the actual is reported at §5.4.
26. **Expected lower bound 140.5 h is likely low** (§3.4 observation: about 143.1 h) → §5.4 uses per-row figures.
27. **Host screen is description only**: pilot 2 was HOST_NOISY (sd 0.0457), rental 1 HOST_OK (plan `:1169-1170`) → a noisy host
    is collected on; its verdict goes into the campaign report (§6.1 item 22).
28. **Re-qualify weakens the gate** from 0.05 to about 0.10 false pass at a true 5 % overhead (addendum §2 `:60-61`) → at most one
    per campaign; both reports listed.
29. **USD caps in `mr-caps.env` are at 2.19 USD/h only** (`mr-caps.env:7`, `:13`) → at another price the operator recomputes and
    prints the USD values before the first stage call (§5.5).
30. **FINAL, replacement and top-up run without `--timing-prior`** (sheet G.3 `:449-451`; open for the reviewer since round 24):
    the freeze prints `NO_TIMING_PRIOR`, keeps the nominal warm-up timeouts and checks only L6's total → expected and allowed for
    these three campaigns (not a stop); a `NO_TIMING_PRIOR` for DEV or DEV-3B is a stop.
31. **The spool loop sees its stop file only once per pull interval (up to 2 h)** (plan `:712`) → to stop it at once, kill the PID
    in `$MR_DIR/spool-pull-loop.lock/pid` (never `pkill -f`).
32. **DEV rehearsal Mac rows C8R6–C8R8 are not automated** (plan `:711`) → the operator runs them by sheet D.1 `:409`.
33. **vLLM logs worst case about 33.5 GiB against the 100 GB preflight floor** (round 33 B.2, plan `:1366-1367`) → margin noted; disk
    is checked at every preflight.
34. **The worst-case spend is 613.5 USD** (610.2 USD before row 9a) against an expected 308–321 USD (309–323 USD with row 9a) (§3.2, §3.4) → top-ups follow expected hours;
    §5.4 and §4.26 stop before an overrun is signed.
35. **Gap S1 (closed 2026-12-18):** the operator sheet had no command lines for the DEV and DEV-3B main path and the FINAL front;
    sheet section I (`a3eb1ce`, `0c7124a`) now gives every pod command in driver order, pinned by
    `tests/test_operator_sheet_dev_final_order.py` (§10) → none beyond §10.
36. **The `l6-cap` and cost-approval lines have never run on a pod** (sheet-only lines; the driver writes a fixed cost approval in
    Python, sheet I `:471`; `l6-cap` ran only in Mac tests) → their first run is on the A100 at R5 / R9 (and the cost line at
    R11, R14, R16) → read the `l6-cap` verdict and the written `operator-cost-approval.json` before `candidate-main`; a refusal,
    exit 2 or 3, or a line that names another campaign: stop and ask. **Fallback (round 40 A.3):** if `l6-cap` on the pod fails
    (exit other than 0 and 3, a missing file, an environment error), copy `estimate.json` to the Mac, run `mr_checks.py l6-cap`
    there with the same parameters, and record both results; the value signed is the value computed on the Mac. The script on
    the pod is not edited during the rental.
37. **`mr-mac.sh push-scripts` is tested as a dry run only** (`MR_DRYRUN=1`; no real copy to a pod yet) → its first real copy is
    on the billed A100 at R3a → any line other than `MR SCRIPTS ON POD: SHA MATCH` (exit 3) is a stop before the DEV
    `init-campaign`; report and ask; without the copy the `l6-cap`, `stop-owned`, `error-stop` and `requalify` pod commands have
    no scripts.
38. **Task 16: G1 at `dd90185` had 3 non-baseline test failures** (`tests/test_slow_test_policy.py`; caused by the test-only commit
    `dd90185`; test files only, image `084c5cc5…` and release files unchanged; G1 had rerun only part of the suite) → **result
    (round 40 A.1):** fixed in `b787406` (part 1: 1 213 passed; serial part: the 13 MLX baseline failures + 1 flaky test,
    recorded in `tests/known-flaky.txt`, 10/10 when run alone, `d7b8847`) → none.
39. **S11 world W1 at the reference design** (Task 16 report `:191-200`): no eligible kernel (gamma ratio 0.992, CI [0.952; 1.032]
    against the band [0.97; 1.03]; drift with load) → W1 runs with `wp5="gates"`, its M3 cells `NOT_COMPARABLE_NO_ELIGIBLE_KERNEL`
    (round 37 item 2 (a)); μ̂ check over 3 % at c = 4 (3.02 %) and c = 16 (3.89 %) → **result (round 40 A.2):** μ̂ is
    sample-size noise (item 41); W1 at the signed design is item 42; the S11 result is §3.6 item 8 → none.
40. **Mac-side steps between DEV export (R10) and FINAL `init-campaign` (R16) while the A100 bills** (R12, R13, R14 if any, R15a;
    §10): expected 0.6–1.0 h at the signed size (S11, `687c502`; shared CPU, not real data), cap 1.5 h (§3.2 row 9a; round 38
    item 5) → the pod idles at the day's rate for that time → the operator runs R12–R13 at once after R10, reports the elapsed
    time at R15a, and stops and asks before the window passes 1.5 h.
41. **The synthetic μ̂ check of DR-2 R2.6 ("< 3 % at the CL levels") fails in 13/30 W1 seeds** because `rel_se` at the CL levels
    c < 16 is 1.5–2.1 % (reviewer round 38 item 3; the study's table gives 1.49–1.99 %, and one of the 13 seeds fails the 3-SE
    test at c = 9 instead); `docs/evidence/mu-check-seed-study-2026-12-18/` (code branch, commit `6ace716`) → this is a check on
    the synthetic world, not applied to real data; recorded as sample-size noise (round 38 item 3) → none. **The rule is not
    changed.**
42. **W1 at the signed design, 10 world seeds** (`docs/evidence/w1-signed-design-2026-12-19/`, `947836b`, README addendum
    `38f52d7`): H1 status 7 REJECTED / 3 UNDECIDED (seeds 104, 108, 109) / 0 HOLDS (HOLDS only if p99 at 0.92 FAILs and every
    mean ≤ 0.75 PASSes). Limitation: 0/10 only bounds the false-confirmation rate from above (about 26 % at 95 %:
    1 − 0.05^(1/10) = 0.259). L1 mean at 0.92 is INCONCLUSIVE 7/10 and FAIL 1/10 in a world where L1 is true, so the paper does
    not interpret that cell. W2 and W3 were not run at the signed design; the evidence on H1 power is one WP run → a real-data
    H1 HOLDS is read with that bound; the 0.92 mean cell is reported, not interpreted → no operator action.
43. **W1 seed 103: in 1/10 runs, the mean-preservation gate passed M3 in a world where L1 is true** (gamma_rho 0.999
    [0.989; 1.010]; outputs deleted for disk, not rerun; `38f52d7` README (c)) → M3 freezes on some L1-true data; reported in
    the paper as a gate property → not blocking; no operator action.
44. **A3 gate, option (i) (signed record `docs/decisions/2026-12-19-paper1-a3-gate-stop-record.md`, 2026-12-19; analysis
    `docs/evidence/a3-gate-analysis-2026-12-19/`, `efb6efa`):** M3-online has a power limitation (chain half-width median
    1.40 × the planned one, max 2.18), stated in P1 and the paper; M3-oracle is not comparable (planning replay deterministic,
    `docs/evidence/sample-size-planning-2026-12-04/scripts/s11_planning.py:193-198`, vs the chain's draws, `analysis/main/pipeline_v4.py:2848-2877`); G5 FAILs in
    W2, W3 and WP, including the world where M3 is true (W2), so a G5 FAIL on real data is not read as evidence against M3 →
    the sample size, the gate and the 1.5 threshold are unchanged; no operator action.

## 8a. Tool behaviour (edge cases pinned by tests, code branch `feature/paper1-main-campaign-code`)

1. **DR-1 H1b with a lost K01 run** (item 66, `4c3b357`): `h1b_scv1` writes `NOT_EVALUATED` with `H1B_K01_RUN_LOST`; freeze accepts
   it; `evaluate` reports H1b `NOT_EVALUATED`. Tests `tests/analysis/test_h1b_scv1.py`, `test_h1b_lost_k01_end_to_end.py`.
2. **G3 FAIL with G6 INCONCLUSIVE gives `UNSUPPORTED_SUPPORT_OR_TELEMETRY`** (item 70, `1bfca70`).
3. **G6 case (ii) cannot occur at the SELECTION attempt floor** (item 70, `1bfca70`).
4. **`REHEARSAL_L7_NOT_APPLIED` says "4 base runs" also for DEV (3 base runs)** (round 24 C; `nvidia_commands.py:9246-9250`):
   stderr only; with the timing prior (R6) the line is not printed; if it appears at R7 the DEV freeze had no prior: stop.

## 9. Decisions the signature confirms (rounds 20–36; each settled unless marked open)

1. One self-resolve per campaign including FINAL (round 20 C.1 item 1).
2. Balance levels 26 / 33 / 53 / 60 / 79 USD kept; top-up formula of §5.2 with rounding up to 5 USD then cap 53 (rounds 20, 22).
3. Operator signs within §3.2; not delegated: §6.2 (rounds 20, 22, 33).
4. Pod creation needs "go"; pod deletion per §6.1 item 17, decided by the researcher at signing (round 22 B (6)).
5. Cap rules and the single table §3.2; USD rounded up (rounds 20, 22, 30, 31, 32; addendum §3).
6. DEV and DEV-3B collect caps by `l6-cap`, ceilings 75.0 / 27.5 h (round 31 B.2).
7. Whole-rental cap = sum of the planned stage caps with re-qualify rows: 278.6 h / 610.2 USD (round 32 A.4; addendum §3),
   with row 9a (round 38 item 5) 280.1 h / 613.5 USD.
8. 12 blocks, one re-qualify, host screen description only (signed addendum).
9. Rehearsal DEV only, round-20 set, cap 18 600 s / 11.5 USD (signed rehearsal-cap record).
10. §1.5 wait before the 7B freeze (round 20 C.1 item 10).
11. Host change needs a new "go" (round 20 C.1 item 11).
12. Schedule-hashes digest from the FINAL inventory entry (round 20 B.1).
13. **Closed by the reviewer (round 40 A.4, 2026-12-19):**
    (a) FINAL, replacement and top-up run **without** `--timing-prior`, as rehearsed (R2, T9); the reviewer withdraws the "yes"
        of round 30 D(2): the prior path for these three campaigns has not run anywhere (§8 item 30; sheet G.3). Line computed on
        the Mac (code branch `docs/evidence/final-warmup-vs-timeout-2026-12-19/`, commit `4eb19c2`; `compute_warmup_timeouts`,
        `nvidia_feasibility.py:187-280`, pilot-2 prior `e5a7d6b6…` and pilot-2 λ̂): nominal warm-up timeout 3 600 s
        (`configs/nvidia-campaign-v4-final.toml:67`) / largest expected warm-up of a FINAL cell 655.6 s (`main7b/E3/RHO020`,
        open-loop schedule source) = **5.49**; replacement minimum 10.98; top-up minimum 2.31 (`main7b/CL-MIX1/K01`, 1 559.7 s).
        No cell is below 1.5, so nothing to report before signing.
    (b) Estimate cap 4.9 h: kept (§8 item 25).
    (c) Expected lower bound: kept as signed; the 143.1 h note stays (§3.4).
    (d) Gap S1: confirmed closed (sheet-vs-driver tests 220 passed at `0c7124a`).
    (e) The top-up cost-approval line writes the 6.0 h cap: accepted. FINAL `stop-owned` before closing (driver order, run in
        R2 and T9): accepted.
    Settled by the researcher's signature (2026-12-19): the A3 gate record, option (i).

## 10. Rental-day sheet (appendix; every step in order, from the operator sheet)

**Where the command text lives.** The full command lines are in the operator sheet (`docs/plans/2026-12-09-paper1-main-rental-
operator-sections-plan.md` at `0c7124a` [ca9fd659], "sheet" below, line numbers at that commit) and in `mr-mac.sh` (header
`:3-32`); this table gives their order and does not copy them, so that one tested text exists. Sections of the sheet at `0c7124a`:
A.3 `:55`, B.3 `:132`, C `:169`, E `:279`, F `:363`, D.1 `:383`, G.1 `:417`, G.2 `:434`, G.3 `:449`, H `:453`, **I `:467`** (I.1
order table `:482-607`; I.2 `:609`, I.3 `:630`, I.4 `:640`, I.5 `:663`). Section I gives every DEV, DEV-3B, replacement, top-up and
FINAL pod command in the driver's order, each one sheet line equal to the driver's argv (sheet `:469`).

**Tests green at code commit `0c7124a`** (sheet-vs-driver and main-rental tests; the tested files are equal at `e23b37e`), run
2026-12-18 with the main `.venv` Python 3.12 at `e23b37e`: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. python -m pytest -q
-p no:cacheprovider tests/test_main_rental_*.py tests/test_operator_sheet_*.py tests/test_rehearsal_contingent_stages.py
tests/test_t9_v4_scripts.py` → **220 passed**, 0 failed. The set includes `tests/test_operator_sheet_dev_final_order.py` (new at
`a3eb1ce`): the I.1 table lists the driver's steps in the driver's order (default path pinned in
`tests/test_rehearsal_contingent_stages.py`, with the replacement and top-up switches) and each step is exactly one sheet line
whose argv equals the driver's. The earlier figure (133 passed at `4cd02ee`, a smaller test set) is history.

**Gap S1: filled on the code branch** (`a3eb1ce`, `0c7124a`; sheet I). The DEV and DEV-3B main path, the FINAL front and the
replacement (A.3) and top-up (B.3) lines are now in the driver's order. Sheet-only lines (no driver argv): `mac.push-scripts`,
`mac.push-prior`, `host-screen`, `l6-cap`, the cost approval of every campaign, the DEV rehearsal, the pre-FINAL gate, the
top-up selection file (the "—" rows of I.1; for the Mac pushes and DEV: `:488-489`, `:496`, `:501-502`, `:507`; gate and
selection: `:558-559`).

"Decides" = who decides at that step's stop point (op = operator session under §6.1; R = the researcher). "I.1 #n" = the row
number of the driver step in sheet I.1.

| # | Step and commands, in order | Source | Decides | Cap / time |
|---|---|---|---|---|
| R0 | **Before the rental (Mac, no pod).** P1 signed (named). Shell: `set -a; . mr-caps.env; set +a`; `MR_DIR`, `MR_COPIES`, `MR_OPERATOR`, `MR_RESEARCHER_STATEMENT`, `MR_SUPERVISOR_STATEMENT`, `MR_RECEIPTS`, `MR_EXPORTS` set (sheet I `:473-480`). `mr-mac.sh free-space` (≥ 5 × export); balance and price read (§5.5); `mr-mac.sh creation <usd>` (≥ 79 USD); low-balance e-mail at 53 USD set | sheet `:7`; `mr-mac.sh:8-9`; §5.1, §5.5 | **R** ("go" with price and balance; top-up) | — |
| R1 | **Create the pod** after "go": template `mtqg07i5m1` (image `…@sha256:084c5cc5…`), Secure A100 SXM 80 GB, `minVcpuCountPerGpu` 20, no network volume | pilot guide C1 `:230-237`; PUSH.md `:18` | **R** | billing starts; setup row 1 |
| R2 | Machine checks (GPU name, `probe_vcpu` ≥ 16, RAM ≥ 64 GB, disk, `nofile` hard ≥ 2304); fail → terminate | guide C2–C3 `:241-257` | op (terminate a failing pod) | row 1 |
| R3 | Assets, weights, `REVISION`, signing helpers, `prepare-assets` (receipt); storage-type condition N7 | guide C4, C4b `:259-279` | R if the storage type differs | row 1 |
| R3a | **Mac → pod, once, before the DEV `init-campaign` (sheet G.1 `:417-432`, I.1 first two rows `:488-489`):** `mr-mac.sh push-scripts` (`:420`) copies `mr-lib.sh`, `mr-error.sh`, `mr_checks.py` to `/workspace/mr-scripts/` on the pod (read-only) and checks their SHA-256 there against the Mac files: `MR SCRIPTS ON POD: SHA MATCH`; a mismatch, a missing file, a failed copy or a pod not ready → `STOP`, exit 3 (`mr-mac.sh:122-133`). Then `mr-mac.sh push-prior` (`:421`; `TIMING PRIOR ON POD: SHA MATCH`, else stop, `mr-mac.sh:134-148`) | sheet G.1 `:424`, `:426` | op; any STOP → R | row 1 |
| R4 | **DEV front** (I.1 #1–6, I.2 `:614-619`: `init-campaign`, `preflight`, `stage`/install/`p1_sign_auth` qualify, `qualify`); then `mr-mac.sh host-screen <qualification-report.json>` (description only; I.2 `:611`); refusal `BA_FIDELITY_OUT_OF_BOUNDS_*` → `MR_CAMPAIGN_ID=nvidia-campaign-v4-dev mr-mac.sh requalify <reason>` (sheet H `:458`), sign, qualify again, host-screen; **first server stop: unsealed receipt → stop** | sheet I.1, I.2; `mr-mac.sh:27-32`; sheet H | op (one re-qualify); R (second refusal, unsealed receipt) | row 2 (7.7 h), row 14 |
| R5 | **DEV estimate** (I.1 #7–10, I.2 `:620-623`); before `l6-cap`: the pod `sha256sum -c` line of the prior (G.1 `:429`) and the preflight `gpu_name` = `NVIDIA A100-SXM4-80GB` (G.1 `:432`; I.2 `:611`); then on the pod `/opt/paper1-harness-venv/bin/python /workspace/mr-scripts/mr_checks.py l6-cap <estimate.json> 56.0 75.0 --timing-prior … --campaign-config …` (`:624`) → the cost-approval line writes the `l6-cap` value (`:625`) | sheet I.2; §3.3 | R on `CAPACITY_REPLICATES_DISAGREE` or `ABOVE_CEILING_ASK` (exit 3) or exit 2 | row 3 (4.9 h) |
| R6 | **DEV freeze** (I.1 #11–14, G.2 `:439-442`): `candidate-main --timing-prior`, `p1_sign_approvals`, main `p1_sign_auth`, `freeze --timing-prior`; read `feasibility-report.json` (`timing` = `TIMING_PRIOR`, ratios ≥ 1.5, shares ≤ 0.70; G.2 `:436`) | sheet G.2 | op signs (§6.1 items 16, 21, 23); R on any refusal or prior mismatch | row 5 |
| R7 | **DEV rehearsal** (I.1 sheet-only row `:507`): print the day's rate with the record's line; hash DEV (`:390`); `init-campaign --rehearsal`, `collect`, `stop-owned`, `verify`, `export` (`:396-400`); `DEV-UNCHANGED` (`:406`); Mac C8R6–C8R8 (`:409`); pass criterion `:411` | sheet D.1 `:383-411` | op on pass; **R** on fail | row 4 (18 600 s) |
| R8 | **DEV collect:** `mr-mac.sh set-campaign` (`MR_CAMPAIGN_ID=nvidia-campaign-v4-dev`); start the spool loop (§10a); `mr-mac.sh collect-start` (I.3 `:632`); I.1 #15–17, I.3 `:635-637`: `collect` with `--spool-dir`, `stop-owned`, `verify`; every 3 h `mr-mac.sh balance <usd>` + `progress` + §5.2 line; `mr-mac.sh handover …` after each step; unconfirmed stop → sheet F (`:368`, `:375-376`) | sheet I.3; `mr-mac.sh:3-7`, `:14-15`, `:20-21`; sheet F | op under §6.1 items 3–6; else R | row 5; expected 37.33 h |
| R9 | **DEV-3B** (I.1 #18–36): `set-campaign`; I.4 `:645-650` front + `host-screen` (+ one `requalify`, sheet H `:459`); `:651-654` estimate; `:655-656` `copy-calibration` from DEV, `source-preflights`; `l6-cap … 19.3 27.5` (`:657`) and the cost-approval line (`:658`); G.2 `:443-446` `candidate-main --timing-prior`, signatures, `freeze --timing-prior`; feasibility read; I.5 `:668-670` `collect`, `stop-owned`, `verify` | sheet I.4, G.2, I.5, H | as R4–R8 (no rehearsal) | rows 6–8, 15; expected 12.82 h collect |
| R10 | **DEV and DEV-3B export** (I.1 #37–38, I.5 `:671-672`); admission-defect check per campaign (E.1 item 6 `:306`; on rc 1: `:314-315`, check again); Mac copy, `verify-copy`, then `mr-mac.sh verify-copy-log <campaign> <rc>` (I.5 `:665`) | sheet I.5; E.1 items 1, 6 `:285`, `:303-318`; `mr-mac.sh:22-23` | op (one re-export), then R | row 9 |
| R11 | **Replacement**, only on a `CLIENT_TIMEOUT_CONFIRMED_STOP` loss, in driver order (I.1 #39–58): `name-replacement` (`:59`; optional `--lost-run` cross-check `:60`), `init-campaign`, `preflight`, `stage`/install/sign qualify, `qualify` (`:62-67`); host-screen, one `requalify` (H `:462`); `copy-calibration` from DEV-3B, `source-preflights`, `name-dev-scenario-freezes` (`:69-71`); cost approval at `MR_REPL_COST_*` (`:72`); `candidate-main`, `p1_sign_approvals`, main `p1_sign_auth`, `freeze` (`:73-76`); `qualify --model main7b`, `collect` (`:78-79`); `stop-owned`, `verify`, `replacement-report`, `export` (`:81-84`); export check, copy, `verify-copy`, `verify-copy-log` | sheet A.3 `:55-87`, A.4 | rule; R on stops | rows C1–C2, C5 |
| R12 | **Mac: pre-FINAL gate** — `coverage_gates_v4` (`:290`), `h1b_scv1` (`:292`) (writes `MR_PRE_FINAL_GATE`; I.1 sheet-only row `:558`) | sheet E.1 item 3 | rule (top-up if a cell fails) | row 9 |
| R13 | **Mac: 7B `fit-dev`** (`:225` / A.6 `:109`); read `mu_hat_check`; **`MU_HAT_USED_HAS_NULL` → stop before FINAL init** | sheet C.1 `:218-228` | **R** | row 9a (with R10 copy and R12): expected 0.6–1.0 h, cap 1.5 h; above: stop and ask |
| R14 | **Top-up** if R12 names a failed cell, in driver order (I.1 #59–78): write `topup-selection.json` (B.2 `:124`; I.1 `:559`); `init-campaign`, `preflight`, `stage`/install/sign qualify, `qualify` (`:136-141`); host-screen, one `requalify` (H `:461`); `copy-calibration` from DEV-3B, `source-preflights`, `name-dev-scenario-freezes` (`:143-145`); cost approval (`:146`, writes the 6.0 h ceiling `MR_TOPUP_COST_*`, `:161`, open for the reviewer, §12); `candidate-main`, signatures, `freeze` (`:147-150`); `qualify --model main7b`, `collect`, `qualify --model external3b`, `collect` (`:152-155`; a model with no cell is skipped); `stop-owned`, `verify`, `export` (`:156-158`); defect check, copy, `verify-copy`, `verify-copy-log`; Mac: coverage again (`:291`), `fit-dev` again with top-up flags | sheet B.3 `:132-161`, B.4; E.1 item 3 | rule; R above rows C3–C4 | rows C3–C4, C6 |
| R15 | **Mac: TRAIN-only report** in the background (`:298`, detached, PID noted, `:301`) | sheet E.1 item 5 | none (not a gate) | §3.6 item 2 |
| R15a | **Cost checkpoint after DEV** (§5.4): report actual / expected; > 1.3 → stop and ask | §5.4 | **R** if > 1.3 | §5.4 |
| R16 | **FINAL front** (I.1 #79–92): `set-campaign`; `init-campaign`, `preflight`, `stage`/install/sign qualify, plain `qualify` (`:178-183`); `host-screen`; one `requalify` (H `:460`); `copy-calibration` from DEV-3B, `source-preflights`, `name-dev-scenario-freezes`, `install-e3-sizes` (`:185-188`); cost approval at `MR_FINAL_COST_*` (`:189`; no `estimate`, so no `l6-cap`); `candidate-main`, signatures, `freeze` (`:190-193`) | sheet C item 1 `:171` | R on any refusal | rows 10, 16 |
| R17 | **7B block** (I.1 #93–94): `qualify --model main7b` (`:195`) → at once `collect --model main7b` (`:196`); ratio or d stop → skip block | sheet C item 2 `:172`, `:210-214` | rule (§6.1 item 10) | row 11 |
| R18 | **3B block** (I.1 #95–96): `qualify --model external3b` (`:197`) → at once `collect --model external3b` (`:198`) | sheet C item 3 `:173` | rule | row 11 |
| R19 | **FINAL `stop-owned`, then S6** (I.1 #97–101; driver order, sheet C item 4 `:174`): `stop-owned` (`:200`); `stage --scope closing` (`:202`), `install_active_stage_manifest` (`:203`), `p1_sign_auth` (`:204`), `closing-check` (`:205`). FINAL has no `verify` step | sheet C item 4 | R on refusal | row 12 |
| R20 | **FINAL `export`** (I.1 #102, `:207`); defect check; Mac copy, `verify-copy`, `verify-copy-log`; FINAL inventory never printed | sheet C `:206-207`; E.1 item 6 | op (one re-export), then R | row 13 |
| R21 | **Last check before the pod is returned:** every campaign exported, defect check rc 0, every copy `verify-copy` PASS, spool verified (`mr-mac.sh verify-spool`); the pod log bundle copied to the Mac with matching SHA-256; `mr-mac.sh delete-check` exits 0 (expected campaigns from the ledgers: dev, dev-3b, final required, plus replacement and top-up when they have a ledger; each exactly one `verify-copy` rc 0 line), and R22 only if it exits 0 | `mr-mac.sh:12`, `:24-26`; sheet E | R if any fails | row 13 |
| R22 | **Delete (terminate) the pod**; stop the spool loop (`touch "$MR_DIR/spool-pull-loop.stop"` or kill its PID); read billing later (the first read lags) | guide C13 `:702` | op if R21 passes in full and the log-bundle SHA-256 match **and** the researcher kept §6.1 item 17 at signing; else **R** | pod no longer bills |
| R22a | **Second copy** of every campaign copy to a second physical disk within 24 h; not a pod gate | plan `:695` | R | — |
| R23 | **Mac: wp5-attest group 1 (7B):** G1, G3 dry run, G6, G4, G7 (`:325-329`) | sheet E.2 | R on any refusal | E.3 `:346-351` |
| R24 | **Mac: WP5 decision** `wp5_gates` (`:330`) | sheet E.2 | rule | — |
| R25 | **Mac: `wp5-contract`:** ELIGIBLE → dry run (`:239`) → **WP5 re-sign record (researcher only)** → write (`:240`); else UNSUPPORTED branch (`:248`) | sheet C.2 `:230-249` | **R signs the re-sign record** | — |
| R26 | **Mac:** wait for the TRAIN-only report's §1.5 line (`STOP_AND_ASK_BEFORE_FREEZE` → ask); `MR_FINAL_WORKLOAD_MANIFEST_SHA256` from the FINAL inventory (`:260`); `sealed_final digest` (`:264`); `schedule-hashes` (`:265`) | sheet C.3; E.2 `:335` | R | — |
| R27 | **Mac: 7B `freeze`** (`:266`); μ̂ check must agree with R13 | sheet C.3 | R on refusal or disagreement | — |
| R28 | **Mac: 3B** `fit-dev` (`:274`) → `wp5_attest --gate G1-3B` (`:275`) → `freeze-3b` (`:276`); no eligible 7B kernel → `--external3b-not-frozen` | sheet C.4 | rule; R on refusal | — |
| R29 | **Mac:** wait until the TRAIN-only report exists and is not empty (`test -s …`) | sheet E.4 `:357` | none | — |
| R30 | **Mac: `evaluate`** (the single FINAL opening) (`:360`) | sheet E.4 | R on refusal | — |

**Mac-side steps between DEV export (R10) and FINAL `init-campaign` (R16) while the A100 bills (critical path; round 38
item 5):** copy + `verify-copy` (R10), R12 pre-FINAL gate (`coverage_gates_v4` 2 s, `h1b_scv1` 4 s on the WP signed DEV tree),
R13 7B `fit-dev` (about 23–35 min at the signed size; WP 2 062 s under shared CPU), R14 only if a cell fails, R15a. **Expected
0.6–1.0 h, about 1.3–2.2 USD; cap 1.5 h / 3.3 USD (§3.2 row 9a).** Source: S11, `docs/evidence/s11-frozen-chain-2026-12/`
(commit `687c502`) README §5 and round-37 answer 4(b); CPU shared, so upper estimates for an idle Mac; not measured on real DEV
data. **Off the critical path** (after the pod is returned, or in the background): 7B `freeze` R27 including G5 (about 8.4 h on
WP: 30 310 s, of which 30 178 s is `_online_coverage_quantiles`); 3B `fit-dev` (135 s on WP) and `freeze-3b` (1.3 s), R28; the
TOST in the TRAIN-only report R15 (8–11 h projected, not measured); `evaluate` R30 (about 2 h on WP: 7 175 s). §8 item 40.

**Inputs no command writes** (reviewer round-19 item 68.3; `tests/test_operator_sheet_file_writers.py` `KNOWN_UNWRITTEN`):
`qualify-authorization.json`, `human-approvals.json`, `main-authorization.json` of the replacement, top-up and FINAL campaigns
(operator session, signer per §6.3; R11, R14, R16); `operator-cost-approval.json` of every campaign (operator session within
§3.2; R6, R9, R11, R14, R16); `prepared-assets-receipt.json` (`prepare-assets`, R3); `$MR_WP5_RESIGN_RECORD` (researcher, R25);
`$MR_FINAL_ARCHIVE`, `$MR_FINAL_COPY_RECEIPT` (R20).

## 10a. Timed spool-pull loop on the Mac (round 20 C.2 (1)(i))

**On the code branch:** `docs/plans/2026-12-05-paper1-main-rental-scripts/mr-spool-pull-loop.sh` [bb156b32], commit `2d6afc0`
(2026-12-15), outside the release. Tests: `tests/test_main_rental_spool_loop.py` (12 passed at `4cd02ee`): the loop is this
record's text and parses; it pulls the campaign in `$MR_DIR/current-campaign` and logs each pull; a failed pull and a floor-action
text leave `ATTENTION-*` files; no campaign → no pull; the stop file ends it; one loop only (lock), a kill releases the lock; the
loop in place with the real `mr-mac.sh` under `MR_DRYRUN=1`; `set-campaign` refuses a bad id.

What it does: every `MR_PULL_EVERY_S` (default 7 200 s) it runs `mr-mac.sh spool-pull` for the campaign named in
`$MR_DIR/current-campaign` (written by `mr-mac.sh set-campaign`, `mr-mac.sh:119-121`) and appends the result to
`$MR_DIR/spool-pull-loop.log`. It never writes on the pod, never runs the floor action, never reads the balance and never signs.

Start: `caffeinate -ims nohup ./mr-spool-pull-loop.sh >/dev/null 2>&1 &` (on mains power). Stop: `touch
"$MR_DIR/spool-pull-loop.stop"`, or kill the PID in `$MR_DIR/spool-pull-loop.lock/pid` (never `pkill -f`). While it runs, the
session does not call `spool-pull` itself. The session checks it at each 3-hourly read (`ps -p`, last log line, `ATTENTION-*`).

## 10b. Hand-over note `$MR_DIR/HANDOVER.md` (round 20 C.2 (1)(ii))

**On the code branch:** `mr-mac.sh handover key=value …` (`mr-mac.sh:20-21`, `:188`) → `mr_checks.py` `HANDOVER_FIELDS`
(`:240-258`), commit `2d6afc0`; atomic rewrite of `HANDOVER.md` and `handover.json`. Tests: `tests/test_main_rental_spool_loop.py`
`test_handover_writes_every_p1_field_and_merges_updates`, `test_handover_refuses_unknown_fields_and_writes_nothing` (in the 12
above). The session runs it after every step. Fields (key: label):

| Key | Field |
|---|---|
| (auto) `updated` | updated (UTC) |
| `pod` | pod: id, host, port, price of the day, created (UTC) |
| `step` | current step (§10 R-number) and campaign; `current-campaign` file content |
| `last_command` | last command run, its rc and log path |
| `next_command` | **next command** (verbatim) |
| `balance` | last balance read (USD, UTC) and the §5.2 formula line |
| `topups` | top-ups done (UTC, USD; researcher's console action) |
| `spool` | last spool pull (UTC, new units) and the loop's PID |
| `self_resolves` | self-resolves used per campaign (§6.1 items 3–4) |
| `signed` | files signed under §6.1 item 16 (path, SHA-256, reported in chat at UTC) |
| `open` | open stops / questions waiting for the researcher |
| `cost_checkpoint` | cost checkpoint (§5.4) result, when done |

## 10c. When the operator session stops (round 20 C.2 (1)(iii); text of this record, no code)

What the researcher does:
1. Read the balance in the Runpod console. At or below 33 USD, or at the missed-read level (26 + 2.19 × hours since the last
   read, §5.1): run the floor action from a Mac terminal — `mr-mac.sh stop-after-run "<reason>"` with `MR_DIR`, `MR_CAMPAIGN_ID`,
   `MR_HOST`, `MR_PORT` as in `HANDOVER.md` — and top up enough to cover the export (15.8 USD above the floor, §5.1).
2. Check the spool loop: `tail "$MR_DIR/spool-pull-loop.log"`, `ATTENTION-*` files. If it is not running, start it (§10a); never a
   second one.
3. Start a new Claude Code session in the records or code worktree: "read P1, then `$MR_DIR/HANDOVER.md`; continue from next
   command". The new session re-reads the balance before any command and reports what it found.
4. Do **not** delete the pod and do not run campaign commands by hand beyond step 1; if no session can be started, keep topping up
   per §5.2 until one can, or ask the reviewer.

## 11. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | reviewer (round 40) | 2026-12-19 | "Đã đọc toàn bộ bản ở f5797db ngày 2026-12-19 (vòng 40) và tính lại bảng trần; không phản đối sau các sửa đổi vòng 40; chưa kiểm số dòng trích dẫn và số test." |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-19 16:08 MSK | "kí P1 (docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md)" (in chat, his own words naming this document; signed version = parent commit 7c3d684 plus this row and the status line) |

The researcher's row is filled only from his own words in chat naming this document (§6 signing rule); the `supervisor_approval`
line of §6.3 is his to write.

## 12. Changes since the version the reviewer read in full (`b7f98fe`, round 20)

1. Round 20 (`02c6961`): cap table with each campaign's cost approval; top-up formula; signer bindings; session hand-over (§10a–c);
   rehearsal set; post-DEV checkpoint; G3 strictness; second copy.
2. Round 22 (`aa3b28d`): rehearsal row 5.17 h / 11.5 USD (signed record); qualify cite to the production path; blank
   `supervisor_approval` line; answers on rounding and signer string.
3. Round 24 (`2be01fc`): timing prior in R6 and R9 (`push-prior`, SHA-256 `e5a7d6b6…`); §8a item 4.
4. Rounds 26–28 (`596e274`, `18f1fbc`, `0a6bf1f`): replacement never run end to end; B/A gate is a production gate; R21
   `delete-check`.
5. Rounds 30–31 (`00c745e`, `4eb1c32`, `d5f95da`): L6 collect caps after `estimate` with ceilings 75.0 / 27.5 h; whole-rental cap
   = sum of stage caps; reading (iii); F1.
6. Rounds 32–35 (`a1cc454`, `65a2ff0`, `fc169a0`, `c1ac2ce`, `ad86f78`): grep note; 12-block qualify and re-qualify rows (whole
   278.6 h); signing rule; re-qualify step; item 21.
7. **Round 36 (`3f88a25`):** final cut filled (release `67d562f3…`, image `084c5cc5…`, template `mtqg07i5m1`, T9 accepted;
   Task 16 hash placeholder); §3.3/§3.3a/§3.3b merged into one cap table §3.2 with superseded figures as history (§3.5); money
   section §5.3–§5.5 (minimum balance, price re-read) and worked example on 140.5 / 146.4 h; FINAL re-projection 76.35 h;
   pre-authorizations split into may / may not (§6.1–§6.2) with items 20–23; §8 rewritten as one line per risk (items 22–35 new);
   §9 condensed; §10 ordered from the sheet with line numbers, sheet-vs-driver tests 133 passed at `4cd02ee`, gap S1 stated;
   §10a/§10b point at the code (`2d6afc0`) instead of proposed text.
8. **Round 37 (this commit, 2026-12-18; not signed):**
   - Task 16 values filled: analysis code hash `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c` at `bdacd38`
     (equal at `dd90185`, `bdacd38`, `0c7124a`; evidence `docs/evidence/task16-hash-s11-2026-12-18/`, `3b177e6`, `e23b37e`);
     empty slot "S11 result: ______ (pending, reviewer round 37 item 5)" in §1 and §3.6 item 8; order line updated (S11 and the
     reviewer's reading come before the signature).
   - Code-branch sources moved from `4cd02ee` to `0c7124a`; SHA-256 re-pinned (computed with `shasum -a 256`, equal to the
     values given): `mr-caps.env` `c8fdf6bb…604d`, `mr_checks.py` `19d7976e…e6f3`, `mr-mac.sh` `85757efd…3ad2`; operator sheet
     `ca9fd659…` (was `7dcf07c0…`). Cap values in `mr-caps.env` unchanged (comments only). `mr-mac.sh` line references moved with
     the new header lines; sheet line references in §3.6, §4, §6.1, §8 and §10 moved to `0c7124a`.
   - §10 aligned with the sheet at `0c7124a`: new step R3a (`mr-mac.sh push-scripts`: `mr-lib.sh`, `mr-error.sh`, `mr_checks.py`
     to `/workspace/mr-scripts/`, SHA-256 checked, mismatch exit 3; then `push-prior`) before the DEV `init-campaign` (the prior
     was pushed at R6 before); `l6-cap` runs on the pod from `/workspace/mr-scripts/`; sheet sections C `:169`, G.1 `:417`, G.2
     `:434`, I `:467` (**note:** the line numbers C `:155`, G.2 `:417`, I `:450` are those of `a3eb1ce`, not of `0c7124a`);
     replacement (A.3, I.1 #39–58) and top-up (B.3, I.1 #59–78) commands listed in driver order; gap S1 closed (§8 item 35);
     sheet-vs-driver and main-rental tests green at `0c7124a`: 220 passed (test set in §10; the 133 of round 36 is history).
   - §8 items 36–40 added (`l6-cap` / cost-approval lines never run on a pod; `push-scripts` dry run only; Task 16 G1 at `dd90185`
     with 3 non-baseline test failures, round 37 item 1; S11 W1 no eligible kernel and μ̂ check, round 37 item 2; Mac-side
     wait between DEV export and FINAL init, ______, round 37 item 4 (b)).
   - **Flagged for the reviewer:** sheet C item 4 (`:174`): FINAL `stop-owned` now runs **before** the closing scope (driver
     order, I.1 #97 before #98–101); the earlier sheet text and P1 R19–R20 had it after `closing-check`. §10 R19–R20 follow the
     driver.
   - **Open question for the reviewer:** the top-up cost-approval line (sheet B.3 `:146`, `:161`) writes the 6.0 h ceiling of
     row C4, because no tool on the pod or the Mac computes F1's "1.5 × the named runs' cost-model time" and the top-up takes no
     `--timing-prior` (G.3); P1's rule of row C4 and §6.1 item 9 is unchanged: ceiling, or a computed value written by hand?
9. **Round 38 (this commit, 2026-12-19; not signed):**
   - Accepted by the reviewer (round 38 item 5): the move of the code-branch base to `0c7124a` and the operator-sheet re-pin
     (`ca9fd659`), recorded here.
   - Item 5: new §3.2 row 9a (R13 window: copy + `verify-copy` + R12 + R13 7B `fit-dev`, between DEV export and FINAL init):
     expected 0.6–1.0 h (S11, `687c502`), cap 1.5 h = 1.5 × 1.0, 3.3 USD at 2.19 USD/h (1.5 × 2.19 = 3.285, up), exp/cap 0.67.
     **New totals (derived):** planned rows 253.5 → **255.0 h** (253.47 + 1.5 = 254.97), 555.2 → **558.5 USD**; whole rental
     278.6 → **280.1 h** (280.07), 610.2 → **613.5 USD** (613.42); expected 140.5–146.4 → **141.1–147.4 h** (about 309–323 USD);
     exp/cap of the summary rows unchanged at 0.58 / 0.53. 278.6 h / 610.2 USD stay only as history (§3.5), as the signed
     addendum value (§7 item 13, §9 item 7) and in §8 item 34's "before row 9a". §4.26 and §6.2 item 5 now say 280.1 h. The §5.2
     worked example stays on the signed 140.5 / 146.4 h basis (row 9a adds at most 1.0 h, 2.2 USD; §3.4).
   - §3.6 item 7: `fit-dev` 7B from S11 (WP 2 062 s shared CPU; R13 about 23–35 min) instead of 230 s. §10 R13 cap column and
     the Mac-side paragraph filled (expected, cap, the off-critical-path steps: 7B `freeze` with G5 about 8.4 h, 3B `fit-dev` and
     `freeze-3b`, TOST in the TRAIN-only report 8–11 h projected, `evaluate` about 2 h). §8 item 40 filled.
   - Item 3 (b): §8 item 41 (synthetic μ̂ check of DR-2 R2.6 fails in 13/30 W1 seeds; synthetic only; rule unchanged).
   - S11 result slot still empty (after round 38 items 2 and 4); status and order lines updated (round 38 item 6).
   - (Superseded in round 39: the note that the code branch still held 278.6 h was removed; `22ca519` changed `mr-caps.env`
     and `tests/test_main_rental_caps.py`, §7 item 13.)
10. **Round 39 (this commit, 2026-12-19; not signed):**
   - A3 gate record SIGNED by the researcher 2026-12-19, option (i) (records `6f82d34`; SHA-256 `1f37c987…`), added to §1
     sources; status and order lines: next = the reviewer reads P1 → the researcher signs P1 naming it → "go" → A100.
   - §7 item 13 reworded (P1 replaces 278.6 h with 280.1 h because row 9a is added; the signed addendum is not edited); code
     commit `22ca519` and the new `mr-caps.env` SHA-256 `52dd8df1…` pinned (§1, §7 item 13); `mr-caps.env` line references
     `:55-60`; the round-38 "code branch not changed" note removed.
   - Code HEAD `cd43104` re-checked: `mr_checks.py`, `mr-mac.sh`, `mr-spool-pull-loop.sh`, operator sheet unchanged; batch plan
     changed (`2313ed6f…`, lines inserted at `:1299`, `:1347`), P1 keeps the plan line references of [484781e5] at `0c7124a`.
   - §8 items 42 (W1 signed design H1 status, limits), 43 (seed 103), 44 (A3 option (i): M3-online power, M3-oracle not
     comparable, G5); item 41 unchanged.
   - S11 result filled in §1 and §3.6 item 8 ("S11 has run; its stop points were handled as follows"), each point with its
     evidence commit; §3.6 item 1 updated.

11. **Round 40 (this commit, 2026-12-19; text only; not signed):** A.1 §8 item 38 result (`b787406`, `d7b8847`); A.2 §8 item
    39 result (items 41, 42, §3.6 item 8); A.3 §8 item 36 `l6-cap` fallback on the Mac; A.4 §9 item 13 closed (a)–(e), with the
    warm-up line of (a) computed in `4eb19c2` (min ratio FINAL 5.49, replacement 10.98, top-up 2.31); A.7 §11 reviewer row;
    A.8 A3 record last line "Option chosen: (i)" and its new SHA-256 `55b063e2…` in §1. §6.3 `supervisor_approval` (A.5) and
    §6.1 item 17 (A.6) are left for the researcher's own words.

## 13. Changes since `3f88a25` (round 36 C final draft → this version)

1. Task 16: analysis code hash `178c6d01…` at `bdacd38` (equal at `dd90185`, `0c7124a`).
2. S11 result filled (§1, §3.6 item 8): S11 has run; its stop points handled (reference worlds not met at the reference design;
   W1 signed design 7 / 3 / 0; WP H1, H2, H4 HOLD; A3 STOP handled by the signed record; μ̂ sample-size noise; G5 FAIL
   diagnostic); not done: W2, W3 at the signed design.
3. A3 gate record SIGNED 2026-12-19, option (i).
4. Code-branch base `0c7124a` (accepted round 38); scripts re-pinned: `mr-mac.sh` `85757efd`, `mr_checks.py` `19d7976e`,
   `mr-caps.env` `52dd8df1` (`22ca519`), operator sheet `ca9fd659`.
5. Cap table: new row 9a (R13 window, expected 0.6–1.0 h, cap 1.5 h / 3.3 USD); planned rows 253.5 → 255.0 h; whole rental
   278.6 → 280.1 h, 610.2 → 613.5 USD; expected 140.5–146.4 → 141.1–147.4 h; deviation §7 item 13.
6. Rental-day sheet §10: step R3a (`push-scripts`, then `push-prior`, before DEV init); every step in driver order with sheet I
   lines; FINAL `stop-owned` before the closing scope; gap S1 closed; sheet-vs-driver tests 220 passed.
7. §3.6 item 7: `fit-dev` 7B from S11 (about 23–35 min at the signed size); off-critical-path steps listed (7B `freeze` with G5
   about 8.4 h, 3B fit, TOST 8–11 h projected, `evaluate` about 2 h).
8. §8 risks 36–44: `l6-cap` / cost lines never run on a pod; `push-scripts` dry run only; G1 test failures at `dd90185`; S11 W1
   reference; R13 window; μ̂ synthetic check; W1 signed design; seed 103; A3 option (i).
9. Open for the reviewer (§9 item 13): timing prior for FINAL, replacement, top-up; interim estimate caps; expected lower bound;
   gap S1 confirmation; top-up cost-approval line (6.0 h ceiling) and the FINAL `stop-owned` order.
