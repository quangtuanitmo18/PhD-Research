# Paper 1 decision record 2 of 2026-12-07: analysis amendments before DEV (G5 role, Q_adm, mean-preservation interval, length diagnostic, H1b note, M8 scope)

- **Status:** **ACCEPTED by the reviewer 2026-12-07 as drafted, with one cross-reference added (§2.6); SIGNED by the researcher 2026-12-07 (§9).** Category B. No code that depends on this record is written before the signature; the Category A fixes of the same ruling (part C) do not depend on it.
- **Ruling implemented:** reviewer ruling of 2026-12-07 on the phase-1 audit, part B (relayed by the researcher in chat, 2026-12-07). Record 1 of the same day (configs and run table, before the release cut) is separate and goes first.
- **Evidence:** phase-1 audit `docs/evidence/pre-s11-red-team-audit-2026-12-07/README.md` (branch `feature/paper1-main-campaign-code`, commit `678f9af`) and the c_adm support check `docs/evidence/pre-s11-cadm-support-check-2026-12-07/README.md` (commit `53a16ef`). Every pilot number cited there is **PILOT_ONLY**; this record cites none of them as a reason for a rule.
- **Amends** (none of these files is edited; their SHA-256 values, checked on 2026-12-07, stay as committed): DR-1 `2026-11-14-paper1-dr1-scope-questions-hypotheses.md` (`68208b9c…9354`), DR-2 `…-dr2-model-set.md` (`dec72b71…98b5`), DR-3 `…-dr3-workload-label-free-mix1.md` (`64efb299…7af4`), DR-4 `…-dr4-campaign-v4.md` (`4f9d61c9…4d44`), DR-5 `…-dr5-inference-and-verdicts.md` (`9a77c551…a1ce`), WP5 `2026-11-11-paper1-wp5-q1-state-contract.md` (`f8576aea…aefb`), the sample-size record `2026-12-04-paper1-main-sample-size-draft.md` (`3933d6e7…1c97`) and the pre-DEV note `2026-12-05-paper1-pre-dev-note.md` (`6c59af75…1a9a`). The first five are locked in `2026-11-14-paper1-v4-signature-record.md`; the four DR digests above equal the locked values. Under DR-5's supersedes rule (`:188`), this record governs the points below once signed.
- **No DEV data exist.** Nothing here changes a threshold, an estimator, a split, a seed or a FINAL test statistic, except where §2 and §4 say so explicitly.

## 1. G5 becomes a reported diagnostic; technical validity decides M3 on FINAL (audit C3)

**Problem (read, audit §3).** M3 reaches FINAL only through `FROZEN_WP5` (DR-2 R4.1 `:135-137`), which needs G5 = PASS (WP5 `:104`, `:123-126`). G5 judges M3's predictions on SELECTION at 0.40, 0.75 and 0.92, including 0.92. So an M3 that fails at high load is stopped on SELECTION and never scored on FINAL: H2 becomes "not tested" (DR-1 `:82`), RQ3 has no numbers (DR-2 `:220-221`), and DR-1 Scenario B (`:141-142`, M3 informative but failing at high load) is in practice unreachable; the study falls to Scenario C (`:143-145`). The audit also found that G5 cannot reach PASS in the code at `fe9db92` (pre-DEV §1 not implemented; fixed as Category A item C.1), and that P(G5 = PASS) was never computed.

**Decision.**
1. **Technical & support validity (TSV)** decides whether the WP5 contract is frozen and whether M3-online and M3-oracle are scored on FINAL, H2 tested and RQ3 answered: gates **G1, G2, G3, G4, G6, G7** of WP5 §3 as signed, plus an eligible kernel from `select_service_family_v4` (step 1, or the Duan step 2; step 3 = no eligible kernel = no M3).
2. **G5 is computed exactly as signed**, with the pre-DEV note §1 reading (no OPEN-DEV tail cell; p99 NOT_TAIL_CELL; region RHO040/075/092), on SELECTION, and is **reported as a diagnostic**: in the WP5 re-sign with values, in the receipt and in the paper. It still opens the Model B gate record of WP5 `:125` when it fails.
3. **Claims.** "M3 is adequate in region R" may be written only if G5 = PASS **and** the FINAL verdicts pass in R. Without both, M3's FINAL numbers are reported as predictions of a model whose DEV adequacy was not established (or was rejected), with the G5 label.
4. **Table 3** always prints the G5 status (PASS / FAIL / INCONCLUSIVE, with the failing sub-gates) beside the M3 rows, and Fig. 5b / Fig. 6 captions carry it.
5. **Unchanged:** every G5 sub-gate and tolerance (WP5 F14; pre-DEV §1), every FINAL threshold, estimator (DR-5 §3), split and seed; H2's statistic and rule (DR-5 R5.7).
6. **Lapsed:** the G5 extra-seed branch (seeds 127, 131, 137; pre-DEV §4 `:97`, `:101-107`; sample-size §6D.2 c `:595-604`), the 2 h pod-wait rule (§6D.12 item 4 `:843-848`) and the S11 stop rule on P(G5 = PASS) < 0.8 (pre-DEV `:48`). Seeds 127, 131, 137 stay reserved and unused. S11 instead reports the two probabilities of ruling part D (at least one eligible kernel; all TSV gates including c support to 16), with the same 0.8 stop line.

**Clauses that change or lapse** (audit §3, verified there against the files):

| Clause | Signed text (short) | After this record |
|---|---|---|
| WP5 header `:9-12`; F1 `:74`; §3 intro `:94-96` | status stays UNSUPPORTED until every §3 gate passes | until every TSV gate passes |
| WP5 G5 row `:104` | "FAIL or INCONCLUSIVE on any metric → not frozen" | criterion unchanged; "→ not frozen" lapses |
| WP5 §4 `:123` | "G1–G7 all pass → … FROZEN_WP5" | G1–G4, G6, G7 + eligible kernel |
| WP5 §4 `:125` | G5 = FAIL → UNSUPPORTED for FINAL; open a Model B record | "UNSUPPORTED" lapses; Model B record stays |
| WP5 §4 `:126` | G5 = INCONCLUSIVE → not frozen; one more OPEN-DEV collection may be planned | lapses |
| WP5 §6 κ check | before any Q1-state SELECTION number (G5) is inspected | unchanged |
| DR-1 H2 `:82` | "Requires M3 to be qualified (WP5)" | qualified = TSV |
| DR-1 Scenario C `:143-145`; §9 `:181` | M3 not qualified by WP5; WP5 gates unchanged | TSV failure only; §9 amended for G5's role (no threshold changes) |
| DR-2 R4.1 `:135-137`; `:18`; §11 `:264` | FROZEN_WP5 with gates G1–G7 unchanged | gates G1–G4, G6, G7; G5 a diagnostic |
| DR-5 `:20`; §8 `:143-147` | SELECTION (WP5 G5) unchanged | procedure unchanged; role is diagnostic |
| Sample-size §6A.5 `:291` | WP5 not FROZEN_WP5 → M3 descriptive; H2 not tested | stays, read as TSV failure |
| Sample-size §6A.5 `:292`; §6A.1 `:182` | G5 INCONCLUSIVE rows | lapse |
| Sample-size §6D.2 c `:595-604`; §6D.12 item 4 `:843-848`; §10 `:939` | extra seeds on the same pod; 2 h wait; open point | lapse; §10 point closed |
| Pre-DEV §1 `:29-36` | G5 reading (p99, region) | stays: it defines the diagnostic |
| Pre-DEV §1 `:48`; §4 `:97`, `:101-107` | S11 stop on P(G5) < 0.8; two-look extra seeds | lapse (replaced by ruling part D) |
| Design §16 `:467-473` | adequacy definition | unchanged; claims follow item 3 |

**Counter-arguments and answers.**
1. *FINAL should confirm a model already adequate on DEV.* — Item 3 keeps that standard for adequacy claims. What changes is only that a G5 failure no longer suppresses the FINAL numbers that answer RQ2, RQ3 and H2, which are questions about where and why the model fails, not claims that it works.
2. *H2 inside a misspecified M3 can move for the wrong reason* (a mean bias can make the online variance pull p99 toward the truth). — H2 compares two variants of the same kernel with the same bias, so a common bias enters both terms of Δ; residual interaction is reported through the G5 label beside H2 and the §4 decomposition. The verdict text says "within M3 as specified", as the H3 amendment `:125` already frames within-model contrasts.
3. *Forking paths: the change follows a pilot probe of a gate the model may fail.* — Disclosed in §8. No threshold, tolerance or metric is changed, G5 is still computed and printed, and the rule is fixed before any DEV row exists. The pilot probe was diagnostic (one SELECTION seed, every label INCONCLUSIVE by construction) and is not cited as the reason; the reason is the logic loop above, which holds for any outcome.
4. *Scenario C is already an honest signed outcome.* — It stays available: TSV failure still leads to it. The amendment removes only the path where a model that is technically valid but inaccurate at high load is silenced, which is the case RQ2 and Scenario B were written for.
5. *Readers may take FINAL M3 rows as validated.* — Item 4 (G5 status beside every M3 row and in figure captions) and item 3 (claim rule).

## 2. Q_adm leaves the simulated kernels (audit C2, option B)

**Reason (identifiability and support, from the design; no pilot value is the reason).** Closed-loop cells cannot form a waiting queue (at most 16 clients for 16 slots), so TRAIN rows with Q_adm > 0 come only from open-loop cells, and mostly from the highest loads; the tail of the queue-length distribution that the simulation visits at 0.85 and 0.92 lies beyond any level that can collect n_min rows, so F4 support would be exceeded in those cells (F12 raises, no clamping). Inside a continuous-batching engine the waiting-queue length does not act on a request already running; as a generative covariate it stands for future batch occupancy, the kind of quantity the information boundary excludes (`future_q` in `_FORBIDDEN_FEATURES`, `analysis/main/service_model.py:103-104`), and in the simulation it creates a queue → service → queue loop that the data cannot identify. Q_adm stays admissible as a covariate for diagnosis (P1-A01 `docs/decisions/2026-09-20-p1-a01-information-queueing-amendment.md:33`: "queue length is an ablation candidate, not a forced predictor").

**Decision.**
1. DR-2 R4.3 (`:144`): the term `[+ δ ln(1+Q_adm)]` is removed from kernels used by Q1-state. The DR-2 `:251` item "whether ln ρ_nom and ln(1+Q_adm) are selected" becomes "whether ln ρ_nom is selected".
2. The candidate set is the six kernels {lognormal, gamma, Weibull} × {base, `_rho`}. The six `*_q` names leave `FAMILIES_V4`.
3. WP5 F4 (`:77`) is permanently `null`; F5 `state_subset` is `["c_adm"]`; `q_adm` leaves the allowed `state_subset` values (`analysis/preregistered/wp5_contract.py:63-71`).
4. **Diagnostic:** on SELECTION, the residual of ln S under the frozen kernel is reported against ln(1+Q_adm) (mean residual per Q_adm level with n ≥ 100, and a descriptive slope). It gates nothing.
5. Category A refusals already implemented under ruling C.3 (a contract with `uses_q_adm` and no q bound; a missing `q_adm` not set to 0) stay as guards.
6. **Cross-reference (reviewer, 2026-12-07).** Signed sentences that still speak of 12 kernels or of `*_q` kernels are read, from this record on, with the six-kernel set of item 2. The files are not edited:
   - b4 CRPS record `2026-12-04-paper1-crps-b4-record.md`: `:12`, `:13`, `:17` (runtime figures for "12 kernels"; they stay as measured, and the v4 freeze scores 6), `:54` (`*_q`, `*_rho_q` rows of the coverage table), `:101`, `:103`, `:174` (§8 point 1: "the v4 freeze scores the 12 kernels {lognormal, gamma, Weibull} × [ln(1+Q_adm)] × [ln ρ_nom]" — now × [ln ρ_nom] only);
   - H3 amendment `2026-12-07-paper1-dr1-h3-amendment.md` §2 item 2 (`:22`, "ln ρ_nom / ln(1+Q_adm) where the kernel has them": ln(1+Q_adm) no longer occurs), and `:105` (the optional Q_adm stratification stays a descriptive split, not a kernel feature);
   - DR-2 R4.3 `:144` and `:251` (amended by item 1); WP5 F4 `:77`, F5 `:78`, F12 `:85`, G3 `:102`, n_min `:112` (the q_adm parts are void by item 3); WP5 `:134-151` (historical discussion of a `_q` winner);
   - DR-1 RQ1 `:54` ("given (L, N, C_adm, Q_adm)"): Q_adm remains a diagnostic covariate, not a kernel feature.

## 3. Mean-preservation gate: the interval as the code computes it (audit C1.1)

**Problem (read).** The gate in `mean_preservation_check` (`analysis/main/service_model.py:1884-1927`) builds a t interval over **runs** (`per_seed_t_interval(ratios)`, one ratio per run). The unsigned spec S5 (`docs/plans/2026-11-14-paper1-v4-model-layer-spec.md:230-236`) says "per-seed t". No signed record fixes the form; signed records fix only the rows (b4 §8 point 2; DR-2 R4.4 point 1).

**Decision.**
1. The gate is signed **as the code computes it**: one ratio Σ E[S]/Σ S per OPEN-DEV SELECTION run (nine runs: 0.40, 0.75, 0.92 × seeds 47, 61, 79), 95 % t interval over those nine ratios, eligible when the whole interval lies in [0.97, 1.03]. This replaces the "per-seed" sentence of spec S5.
2. `train_rho` is pinned per DR-2 R4.4 point 1: the OPEN-DEV TRAIN rows of that model (with record 1, this includes the 0.20 TRAIN cell). Non-ρ kernels use CL-MIX1 + OPEN-DEV TRAIN.
3. The ratio per load (`ratio_by_load`, Category A item C.5) is printed in the model-freeze record. It is descriptive and changes no eligibility.
4. Known property, stated: pooling across loads widens the interval by between-load drift and can let a bias at a single load pass; the per-load table is how a reader sees it.

## 4. Length model: a diagnostic baseline and an exact decomposition of H2 (audit C4)

**Decision.**
1. The registered hazard is kept unchanged (DR-3 R3.5, `:63`): h(n | L) = logit⁻¹(α₀ + α₁ ln(1+n) + α₂ ln(1+L)), censored at M.
2. **M3-empPMF** is added as a diagnostic variant: the same frozen kernel and the same random numbers as M3-online, with N drawn from the TRAIN empirical capped PMF of N within each L_bin (fitted on TRAIN only, the rows of the length fit). It produces no verdict of its own and no Table 3 column.
3. Per FINAL run r at 0.85 and 0.92:
   - e_spec,r = |e_p99,r(M3-online)| − |e_p99,r(M3-empPMF)| (hazard specification error),
   - e_cond,r = |e_p99,r(M3-empPMF)| − |e_p99,r(M3-oracle)| (not knowing N given L_bin),
   - so e_spec,r + e_cond,r = Δ_r of H2 (DR-5 R5.7), exactly.
4. H2 is unchanged.
5. **Registered secondary comparison:** e_cond > 0 at 0.85 and at 0.92, with the DR-5 §3 interval on the per-run values (the rule H2 uses). This is the part interpreted as the cost of not knowing N in advance. It is secondary: it does not change H2's verdict or any scenario.
6. Amended: DR-2 §1 model set (`:39-49`, diagnostic variant added), DR-2 §7 reported quantities (`:215-221`), DR-1 RQ3 row (`:56`, the decomposition is reported with RQ3), DR-5 R5.7 (the two terms and the secondary comparison). 0 GPU hours.

## 5. H1b note and prompt-cluster sensitivity; fixed-pool inference (audit C5.3, C5.4)

1. DR-1 H1b (`:81`) keeps its request bootstrap. The report states that the interval is conditional on the fixed TRAIN prompt set: by design (R3.11 note §2) seeds 11 and 29 of CL-MIX1 K01 serve largely the same prompts in the same order.
2. A prompt-cluster bootstrap of SCV₁ (resampling prompt_id clusters) is reported beside it as a descriptive sensitivity. It does not decide H1b.
3. FINAL marks cycle a fixed per-bin pool in a frozen order (`seeded_order_per_bin_split_cycling`, `repeated_prompts_within_split: true`; pinned by `run_inventory_sha256`). The manuscript states that FINAL inference is conditional on that fixed pool. No code or asset changes.

## 6. M8 on FINAL (audit C6)

M8 (N repeatability, DR-4 §4 `:113`, from DR-3 R3.11) is computed on FINAL over all runs and per E3 load, and reported descriptively; it gates nothing. This closes the sample-size §8 (`:905`) "open" note for FINAL M8. Wiring is Category A (ruling C.4).

## 7. Downstream changes, only after both signatures

- `analysis/preregistered/wp5_gates.py` `wp5_decision` (`:478-503`) and action texts (`:400-412`); the G5 report producer (audit D2) and the D3 circularity (a G5 candidate contract read under §1);
- `FAMILIES_V4` with six names; `wp5_contract.py` `state_subset`;
- M3-empPMF and the e_spec / e_cond / secondary comparison in the FINAL report and Table/Figure captions;
- the H1b cluster sensitivity;
- Plan C decision table (`:629-649`), Plan D `:65-66`, Task 10 H2 rule, Task 16 S11 probabilities (ruling D);
- WP5 re-sign template: G5 reported as diagnostic.

## 8. Disclosure

This amendment follows an external logic review (researcher with ChatGPT and Antigravity), a read-only audit of code and records, and diagnostic probes on pilot-2 data (PILOT_ONLY: one SELECTION seed per load). It is written before any DEV data exist. It changes no threshold, tolerance, estimator, split or seed of a confirmatory test. §1 changes the role of a gate whose criteria stay as signed; §2 removes a covariate on support and identifiability grounds; §3 fixes an unsigned interval to the code's form; §4–§6 add reporting only (one secondary comparison in §4.5).

## 9. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-07 | "Biên bản 2 được chấp nhận, ngày 2026-12-07." |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-07 | "kí 1 và 2" (signed in chat, records 1 and 2 together, at `22217e6`) |
