# Paper 1 decision record DR-1: scope, main question, RQ1–RQ4, hypotheses H1–H4 (2026-11-14)

**Status: SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("kí đi"), with the choices of the signature sheet `paper1_chot_truoc_khi_thue_may.md` §A, before any pilot v4 run. Contains no data.** Prepared before any pilot v4 or campaign v4
run. Nothing in this record was informed by measurements; no GPU, download or billable action
was performed. Items marked **[SUPERVISOR]** need Prof. V.A. Bogatyrev's agreement in addition to
the researcher's signature (plan v2.1 §14).

- Category B: changes the pre-registered research questions, removes pre-registered cells
  (E4, MIX2) from Paper 1 and adds a falsifiable hypothesis set. Sign-off required before the
  campaign v4 configs, the manuscript or any analysis code are changed (guardrail 5), and before
  pilot v4 (decision D-I1).
- Authority: decision document `paper1_quyet_dinh_chinh_sua.md` (2026-11-14; D-A1, D-A2, D-A3,
  D-B2, D-H6) and plan `paper1_phuong_an_chot.md` v2.1 (§0, §1, §2, §10.4, §12, §14). Where the
  two differ, the decision document applies (its own preamble).
- Amends: design `docs/specs/2026-09-16-paper1-research-design.md` §3–§4 (questions);
  P1-A01 `docs/decisions/2026-09-20-p1-a01-information-queueing-amendment.md` ("Locked research
  interpretation", RQ labels); methodology revisions `docs/decisions/2026-11-01-paper1-methodology-revisions.md`
  D9 (RQ4a/RQ4b naming); headline record `docs/decisions/2026-11-13-paper1-headline-display-items.md`
  §3 and §7 A1 (conclusion sentences and RQ mapping; display items are amended separately by A-1).
- Defers (does not revoke): `docs/decisions/2026-11-13-paper1-mix2-rules-before-data.md` and
  `docs/decisions/2026-11-13-paper1-mix2-weights-freeze-draft.md` (MIX2 moves to Paper B / thesis
  pool; those records stay valid for that use).
- Unchanged: measurement infrastructure and the vLLM patch, the information boundary (P1-A01),
  TRAIN / SELECTION / FINAL isolation and "FINAL is opened once", adequacy tolerances (DR-5 keeps
  them), the Task 12b rule, DEADLINE-CAL and the definition of d₀ (A2 of the headline record), the
  WP5 Q1-state contract procedure.

## 0. Why this record exists

1. The registered design lists four RQs, about twenty metrics, MIX1 and MIX2, periodic arrivals
   (E4) and two transfer modes. It has no single claim that a reviewer can accept or reject, and
   the RQ labels differ between P1-A01, the report schema and the manuscript (headline record
   §4 item 1 and §7 A1).
2. A falsifiable hypothesis set fixed before data turns "we measured many things" into tests
   whose failure is a publishable result (decision §6).
3. Removing MIX2 and E4 takes the family labeller (κ gate) off the critical path (D-B1) and
   removes two cells that support no trend claim (headline record §4 item 4).

## 1. Main question (Q\*)

Within which load range do request-level queueing models, calibrated only on separate
calibration experiments, predict the probability of timely service P(T ≤ d) and the quantiles of
the sojourn time T on held-out runs within pre-declared tolerances; and near saturation, is the
remaining error due to the abstraction of batch sharing or to the uncertainty of the output
length?

T is engine-side sojourn time (DR-4 §3, D-C1). "Held-out" means FINAL runs never read before the
freeze (guardrail 7).

## 2. Research questions (replace the RQ labels of P1-A01 and D9 for Paper 1)

| New label | Question | Data | Answered by (A-1) |
|---|---|---|---|
| **RQ1 (calibration)** | Are the conditional law of S given (L, N, C_adm, Q_adm) and the state-dependent service intensity μ(c) stably calibrated on the calibration experiments? | TRAIN fit, SELECTION choice; FINAL admission records for held-out CRPS of S | Fig. 2, Fig. 5a |
| **RQ2 (main)** | For L1-const, L1 and M3: in which load range are the errors of E[T], p95(T), p99(T) and P(T ≤ d₀) within the tolerances on FINAL? | E3 FINAL, 6 loads × 6 seeds | Table 3, Fig. 3, Fig. 4 |
| **RQ3 (mechanism)** | At ρ_nom ≥ 0.85, how much error is due to output-length uncertainty (online − oracle) versus the abstraction (oracle error)? | E3 FINAL at 0.85 and 0.92 | Fig. 5b, Fig. 6 |
| **RQ4 (external validation)** | With θ_H recalibrated on the 3B model and the 7B structure kept, do the RQ2 verdicts hold? | E5 FINAL-3B at 0.40 and 0.85 | Table 4 |

Label mapping, stated once in the manuscript and in the report schema (D-A3):

| This record | P1-A01 | Report schema (`evaluate.py` `_build_v3_rq_rows`, `:3327`) |
|---|---|---|
| RQ1 calibration | RQ1 conditional service distribution | report RQ1, service-distribution part |
| RQ2 main | RQ2 queue prediction + RQ4 adequacy regions | report RQ2 rows + per-model adequacy labels |
| RQ3 mechanism | RQ3 oracle/online difference | report RQ1, oracle-vs-online part |
| RQ4 external validation | (not in P1-A01; D9 "RQ4a") | report RQ4a / RQ4b (3B); RQ4b is no longer deferred (DR-2 §4) |
| — (removed) | — | report RQ3 = E4 bursty/periodic arrivals: removed from Paper 1 |

Consequence: after signature, the report schema labels must be renamed in one commit with a test
that greps the repository for the old mapping (D-A3 check). That is a code change and needs its
own authorisation (guardrail 4); this record only fixes the target labels.

## 3. Hypotheses and rejection rules (fixed before data)

Errors e are per-run errors defined in DR-5 §2; "interval" means the DR-5 primary interval
(per-seed t interval, 6 FINAL seeds). Loads are nominal (ρ_nom).

| | Statement | Basis | Rejected if |
|---|---|---|---|
| **H1** | L1 passes the E[T] tolerance at every ρ_nom ≤ 0.75, but does **not** pass p99(T) at 0.92 (p99 only; P(T ≤ d₀) at 0.92 is reported descriptively). | L1 assumes exponential (memoryless) work per request at every c; real N is capped at M and not exponential, so L1 can match the mean through μ(c) but not the tail. Synthetic check (reference numerics, W3): L1 p99 error is +0.30 to +0.46 (`FAIL`) at 5 of 6 loads, including 0.20, and +0.28 (`INCONCLUSIVE`) at 0.85; the cause is the work-distribution shape, not the K limit. Descriptive diagnostic: L1 p99 error at 0.20 separates the two mechanisms. | L1 is `PASS` on p99(T) at 0.92, or L1 is `FAIL` on E[T] at any load ≤ 0.75 (plan §2 wording). `INCONCLUSIVE` at 0.92 leaves H1 undecided (reported as such). **[RESOLVED 2026-11-14]** The statement is p99 only, matching the rejection rule (W3 synthetic: P(T ≤ d₀) at 0.92 `PASS` while p99 `FAIL`). |
| **H1b** (direction, secondary) | If the 95 % interval of SCV₁ (squared coefficient of variation of S in the TRAIN CL-MIX1 k = 1 runs, seeds 11, 29; request bootstrap) lies entirely below 1, then ē_p99(L1) at 0.92 > 0 (L1 over-predicts the tail); if entirely above 1, ē_p99 < 0. If the interval contains 1, no direction is predicted and H1b is reported as not applicable. The prediction is written into the freeze record before FINAL. | Heuristic, not a theorem: the exponential-work assumption over-states variability when the real work is less variable (capped N) and under-states it when the work is a high-variance mixture. Synthetic W3 (SCV 0.87): ē_p99 = +0.30 at 0.92, as predicted. | The interval of ē_p99 at 0.92 lies entirely on the side opposite to the prediction. |
| **H2** | At ρ_nom ∈ {0.85, 0.92}: Δ = \|e_p99(M3-online)\| − \|e_p99(M3-oracle)\| > 0, with the interval excluding 0. | N is the largest source of variation of S. | At either load the interval of Δ contains 0 or lies below 0. Requires M3 to be qualified (WP5); otherwise H2 is "not tested" (scenario C). |
| **H3** | On SELECTION, the residual of ln S under the M3 oracle kernel has no systematic correlation with A_i, the number of requests admitted while request i is in service: \|ρ_Spearman\| < 0.1 with the interval excluding ±0.1. | Tests the "service drawn once at admission" assumption of M3. | \|ρ_Spearman\| ≥ 0.1 with the interval excluding 0.1 in absolute value. Rejection is reported as a failed assumption and motivates Paper B; it does not stop the FINAL evaluation. |
| **H4** | L1 improves on L1-const on E[T] in at least 3 of the 4 loads ρ_nom ∈ {0.20, 0.40, 0.60, 0.75}, measured by Δ_r = \|e_ET,r(L1)\| − \|e_ET,r(L1-const)\|, paired on the same runs, interval entirely below 0. The R(t₀) comparison is descriptive. | L1-const (μ_m = m·μ_n/n) ignores the batching gain at small m, which dominates at low and medium load. A single-point R(t₀) comparison can favour the wrong model through error compensation: in synthetic worlds W2 and W3, L1-const is closer in P(T ≤ d₀) at 5 of 6 loads although L1 is closer in E[T] at 4 of 4 loads ≤ 0.75 (point estimates, reference numerics). | Fewer than 3 of the 4 loads have the interval of Δ_r entirely below 0. |

Rules common to H1–H4:

- Only Table 3 (A-1) and H1–H4 are tests (D-F5). Every other table is descriptive and says so.
- No multiplicity correction is applied across H1–H4; each hypothesis is reported with its own
  interval. This is a choice fixed here, not after data. **[SIGNED 2026-11-14: no correction]**
- RQ4 (3B) has no hypothesis of its own; its verdicts are reported as they come (plan §2).
- H3 uses SELECTION seeds 47, 61, 79 (three clusters); its interval is the per-seed t interval with
  2 degrees of freedom (DR-5 §3). With three clusters the interval is wide; an "undecided" H3 is a
  foreseeable outcome and is reported as such.

## 4. Scope

### 4.1 In scope

- 7B (Qwen2.5-7B-Instruct): open-loop Poisson arrivals, ρ_nom ∈ {0.20, 0.40, 0.60, 0.75, 0.85,
  0.92}; plus one **descriptive** bursty-arrival cell E6 (Gamma renewal, shape 0.5, ρ_nom = 0.75; DR-4
  R4.9b) that carries no hypothesis and cannot change any conclusion below; workload MIX1 only (4 marks (L, M) = (64, 32), (256, 128), (1024, 256), (4096, 512), equal
  weight; DR-3); NATURAL_EOS for every open-loop and closed-loop cell, FIXED_LENGTH only in E1.
- 3B (Qwen2.5-3B-Instruct), external validation, minimal form: θ_H recalibrated on 3B DEV data
  with the model structure frozen on 7B; FINAL at ρ_nom ∈ {0.40, 0.85} (DR-4).
- Models: L1-const, L1, M3 (online / oracle); L0 as a secondary reference (DR-2).
- Configuration: vLLM 0.25.0, 1 × A100 SXM 80 GB, `max_num_seqs` K = 16, chunked prefill, FCFS,
  temperature 0 (all locked in `src/paper1/nvidia_contract.py:823-831`).

### 4.2 Out of scope for Paper 1

| Removed | Reason | Goes to |
|---|---|---|
| MIX2 (cells OPEN-DEV/MIX2-RHO075, MIX2-RHO092, E3/MIX2-RHO075, MIX2-RHO092) | Two points support a comparison, not a boundary in CV(N); they put the family labeller on the critical path. | Paper B / thesis pool. The signed MIX2 records stay valid for that use. |
| E4 (E4/MIX1-PERIODIC) | Weak substitute for trace-driven arrivals; one sentence in the paper. | A later paper with trace or bursty arrivals. |
| E5 sequential and closed-loop cells S01–S04 | Not needed once 3B recalibration uses CL-MIX1-3B (DR-4); Q1-state gives no number for them anyway (WP5 F13). | Removed. |
| E1 H01, H02 (FINAL sequential cells) | Held-out S evaluation moves to the admission records of E3 FINAL (plan §5 note). | Removed. |
| Preemption and KV-memory pressure | Not expected at K = 16 (plan §1.2; a configuration bound, not a measurement). Measured and reported (DR-4 §4). | Paper B or Paper 2. |
| Iteration-level simulation (Vidur, BLIS) | Done by others; not the question here. | Not done. |
| Dynamic LPS with general / PH job sizes | Core of Paper B. | Paper B. |
| M/G/c approximations (Kimura, Whitt) | Not needed for Q\*. | Reproducibility package if time allows. |

### 4.3 Paper A / Paper B boundary **[SUPERVISOR]**

- Paper 1 (this paper, "Paper A") validates request-level models whose service is either a
  state-dependent birth–death intensity μ(c) (L1, L1-const) or a duration drawn once at admission
  (M3). It does not model how a request's progress changes after admission.
- Paper B takes up dynamic processor sharing with general job sizes and any re-positioning towards
  the KV-limited regime. Whether Paper B is re-positioned towards the KV-limited regime is **not
  decided** here (plan §14 item 3).
- A failed H3 or scenario B (§5) is reported as motivation for Paper B; it is never used to change
  a Paper 1 model after FINAL.

## 5. Conclusion sentences fixed in advance (replace §3 of the headline record)

Exactly one scenario is used, selected by the WP5 outcome and Table 3, not by preference
(plan §10.4):

- **A.** At least one model `PASS` on all four quantities over a load range [a, b]: state the
  range, the errors outside it, and λ_max for the declared targets (DR-5 §6).
- **B.** L1 and M3 both `FAIL` at high load: state the load at which the failure starts and the
  share of the error due to N (RQ3); this is the motivation for Paper B.
- **C.** M3 not qualified by WP5: the conclusions rest on L1-const and L1; the failing WP5 gate is
  named; this is a limitation of this study, not evidence against request-level modelling.
- **In every scenario:** report G, μ̂(c), H1–H4 whether rejected or not, RQ4, and every
  `INCONCLUSIVE` verdict as it came.

## 6. Novelty statement (narrow; D-A2) **[SUPERVISOR]**

The paper claims novelty only for the pre-registered, held-out validation of request-level
queueing models for continuous-batching inference servers with quantile and P(T ≤ d) targets up
to ρ_nom = 0.92 and the oracle/online error decomposition. It does not use «впервые», and it does
not claim novelty for state-dependent service-rate models in general (prior work of the
supervisor's group on containers) nor for single-request deadline probabilities. The Russian
wording of the three novelty items is fixed in the plan §10.2 and is approved with this record.

## 7. Open values

| Item | Value | When fixed |
|---|---|---|
| Multiplicity rule across H1–H4 | none | signed 2026-11-14 |
| Whether the NТВ editor allows 12 pages | — | P0 (editor's reply); 8-page fallback in A-1 §4 |
| Paper B re-positioning towards the KV-limited regime | not decided | supervisor, P0 |

## 8. Consequences for other documents (applied only after signature)

1. Design §3–§4 and P1-A01: add a pointer to this record (RQ labels and H1–H4 supersede the
   Paper 1 RQ set; P1-A01's information boundary is unchanged).
2. Headline record: §3 (three conclusion sentences) is replaced by §5 of this record; §2 and §7
   are amended by A-1.
3. MIX2 records: add a status line "deferred from Paper 1 by DR-1 (2026-11-14); valid for Paper B
   / thesis pool".
4. Report schema labels (`evaluate.py` `_build_v3_rq_rows`): renamed under separate
   authorisation (implementation spec `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md`, item S9).
5. Manuscript `manuscript/paper1_ru.tex`: rewritten later (P5); not touched by this record.

## 9. What this record does not change

- Any estimator, threshold, tolerance or split (DR-2, DR-3, DR-5 handle the model, workload and
  inference changes; tolerances are unchanged).
- The WP5 contract fields, gates and thresholds (n_min, δ_blk, δ_pre, k_sensitivity).
- The frozen releases (v12, v13), campaign v2/v3 configs, raw data, historical bundles.
- Any code in `src/paper1/` or `analysis/main/`.
- The decision to open FINAL once.

## 10. Verification performed for this draft

Read only. Files read: `CLAUDE.md`, `AGENTS.md`; signed records `2026-11-11-paper1-wp5-q1-state-contract.md`,
`2026-11-13-paper1-headline-display-items.md`, `2026-11-13-paper1-task12b-rule-amendment.md`;
`configs/nvidia-campaign-v3-{dev,final,main,pilot}.toml` (parsed with `tomllib`); `analysis/main/evaluate.py`
around `:3327-3345`; `src/paper1/nvidia_contract.py:806-831`. Code baseline: branch
`feature/paper1-v14-analysis-fixes`, HEAD `f0dab73`. No test, ruff or graphify command was run.
Literature named in §6 and in the plan was not re-checked for this record.

## 11. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §1–§5, §7 | Thanh (quangtuanitmo18) | | |
| Supervisor agreement — §4.3, §6, removal of E4/MIX2 | Prof. V.A. Bogatyrev | | |
| Committed after signing (branch, commit) | | | |

## Sign-off (2026-11-14)

- Signed by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("1 kí đi"), before any pilot v4 or campaign v4 run; no v4 data exist.
- Choices made at signature: no multiplicity correction across H1–H4 (each hypothesis answers its own question; the paper makes no pooled claim of adequacy and says so); H1 on p99 only; E6 descriptive (§4.1).
- **Supervisor.** Prof. V.A. Bogatyrev replied to the memo of 2026-11-14 (question, hypotheses H1–H4, model set, novelty statement, optional non-Poisson descriptive series): «да, я поддерживаю направление для статьи, жду статью». Items marked [SUPERVISOR] are covered by that reply at the level of direction; changes made after the memo (E6 adopted, R4.12, campaign 109 runs / ≤ 278 000) are reported to him in the next update and do not need re-signature unless he objects.
- **Supersedes.** Where this record conflicts with a record listed in its *Amends* line, this record prevails from 2026-11-14; the amended records are not edited (their signed text and digests stay as committed).
- To be committed verbatim to `docs/decisions/` (same file name); the SHA-256 of this file is listed in `2026-11-14-paper1-v4-signature-record.md`.
