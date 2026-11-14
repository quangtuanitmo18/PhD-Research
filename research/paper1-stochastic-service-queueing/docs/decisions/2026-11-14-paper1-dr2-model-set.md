# Paper 1 decision record DR-2: model set — L1-const, L1, M3, L0 (2026-11-14)

**Status: SIGNED by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("kí đi"), with the choices of the signature sheet `paper1_chot_truoc_khi_thue_may.md` §A, before any pilot v4 run. Contains no data.** Prepared before any pilot v4 or campaign v4 run.
Values that depend on measurements are blank and marked **[PILOT]** (pilot v4), **[DEV]**
(TRAIN / SELECTION) or **[CAL]** (CAP-CAL / DEADLINE-CAL). Items marked **[SUPERVISOR]** need
Prof. V.A. Bogatyrev's agreement.

- Category B: adds two queue models (L1-const, L1) and an estimator (μ̂(c)), demotes Q0, changes
  how every simulated model is scored (finite-window point prediction, §6), and adds a candidate
  covariate (ln ρ_nom) to the M3 kernel. Sign-off required before any change in `analysis/main/`
  (guardrails 4 and 5) and before pilot v4 (D-I1).
- Authority: decision document `paper1_quyet_dinh_chinh_sua.md` (D-E1–D-E4, D-E6, D-E9, D-G2, §4.3)
  and plan `paper1_phuong_an_chot.md` v2.1 (§6, §8.5, §12 DR-2).
- Depends on: DR-1 (model roles in RQ2–RQ4), DR-3 (hazard features), DR-4 (data used for
  calibration), DR-5 (scoring and intervals).
- Amends: research design §11 (queue abstractions); WP5 contract §6 "κ check" consequence (§5.3
  below; the κ computation itself is kept); headline record §2.1 column groups (taken up in A-1).
- Unchanged: WP5 contract fields F1–F17, gates G1–G7 and thresholds (`n_min` = 100, `δ_blk` = 0.05,
  `δ_pre` = 0.01, `k_sensitivity` = {8, 12, 16}); the Gap 8B finite-window empty-start origin
  (option 8B-1); the S0 identity; `mc_replications` = 200 and the replication seed derivation
  (`QueuePolicy`, `analysis/main/service_model.py:301-303`); tolerances (DR-5).

## 0. Why this record exists

1. The registered ladder has Q0 (M/G/1 mean), Q1-serial (single server, Lindley) and Q1-state
   (K-slot, WP5). Q0 and Q1-serial use the isolated single-request law and ignore batching by
   construction (design §11.1–11.2); the WP5 κ check exists because they may be uninformative at
   every load. A reviewer will ask for at least one batch-aware analytical model that has been
   validated (decision §1).
2. The official thesis plan (§6.4) requires a "fixed service rate" baseline; L1-const is that
   baseline and is a special case of L1, so H4 isolates the effect of load-dependent service
   intensity.
3. The current code scores simulated models with quantiles of the replications pooled together
   (`analysis/main/queue_models.py:639-645` and `:846-852`, estimator `_empirical_quantile`
   `:209-214`, an inverse-ECDF rule), while the measured side uses the Hyndman–Fan type 7
   quantile per run (`analysis/main/evaluate.py:111-120`, `uncertainty.py:729`). D-E1 and D-E4 require
   one estimator, applied per replication, and the mean over replications as the prediction.

## 1. Model set and naming

| Paper name | Queueing class | Role in Paper 1 | Code name today | Code name after implementation |
|---|---|---|---|---|
| **L1-const** | M/M/K, fixed per-channel rate μ = μ̂(K)/K, unlimited FCFS queue | "fixed service rate" baseline (thesis plan §6.4); H4 reference | — | `L1-const` (new) |
| **L1** | M/M/1-LPS_K birth–death: total death rate μ̂(min(n, K)) | main analytical model; H1, H4 | — | `L1` (new) |
| **M3** | K-slot simulation; each request's service time drawn once at admission from the conditional kernel; online and oracle variants | "proposed stochastic conditional model"; H2, H3; mandatory WP5 | `Q1-state` | `Q1-state` (paper name M3) |
| **L0** | M/G/1 with the isolated law S0 (P-K mean; Lindley for the distribution) | secondary reference: one paragraph, G, no column in Table 3 | `Q0` (mean), `Q1-serial` (distribution) | unchanged |
| **Q2** | measured reference | FINAL runs only, opened once | Q2 | unchanged |

The manuscript uses the paper names; the reproducibility package carries this mapping.

## 2. L1 — M/M/1-LPS_K with state-dependent service intensity

### 2.1 Estimator of μ(c) (D-E2)

**R2.1 Trajectory.** For each run, the running count c(t) is the size of the engine's running set,
taken from the admission event log (`AdmissionEvent.running_ids`, `src/paper1/vllm_admission.py:218-237`),
on the single monotonic clock of that log (`monotonic_ns`, `clock_domain_id`). c(t) is
piecewise constant between consecutive events.

**R2.2 Reconstruction gate (D-C4).** c(t) rebuilt step by step from the QUEUED /
FIRST_SCHEDULED / READMITTED / PREEMPTED / COMPLETED / CANCELLED / FAILED events must equal
`len(running_ids)` at every event, and every id must join to a known request of the run. A run
that fails the gate contributes nothing to μ̂ and is listed. Preemptions decrease c without a
completion and are not deaths.

**R2.3 Window.** The measurement window of the run only (drained empty origin, Gap 8B, to the last
terminal event of a measurement attempt). Warm-up time is excluded. **[SIGNED 2026-11-14]**

**R2.4 Counts.** For c = 1, …, K: D_c = number of COMPLETED events at which the running count
immediately before the event equals c; τ_c = total time with running count equal to c.
CANCELLED and FAILED events end a residence but are not counted in D_c.

**R2.5 Estimate and pooling.** μ̂(c) = D_c / τ_c (birth–death maximum likelihood), pooling the
TRAIN runs (seeds 11, 29) of CL-MIX1 (all k) and OPEN-DEV (all three loads). The closed-loop
throughput X(k) is reported for comparison only and never enters μ̂.

**R2.6 Precision gate.** Relative standard error 1/√D_c ≤ 5 % for every c = 1, …, 16, i.e.
D_c ≥ 400. **[SIGNED 2026-11-14 — conflict resolved by the two-tier gate below]** The decision document (D-E2) states the
gate as relative standard error ≤ 5 %; the plan table §5.1 states "half-width of the confidence
interval of r̂(k) ≤ 5 %", which requires D_c ≥ (1.96/0.05)² ≈ 1 537. This draft follows the decision
document (it prevails); the choice must be confirmed at signature because it changes the
top-up trigger in DR-4 §5. **[SIGNED 2026-11-14 RESOLUTION]** The two gates concern different
quantities: the plan's half-width rule is for the closed-loop throughput r̂(k) and stays. For μ̂(c)
use two tiers (reference numerics Finding R1): at CL levels k ∈ {1, 2, 4, 8, 12, 16},
1/√D_c ≤ 2.5 % (D_c ≥ 1 600); at other c, D_c ≥ 200. Synthetic verification: |μ̂ − μ| ≤ 3 SE at
every c and < 3 % at CL levels.

**R2.7 Capacity consistency.** |μ̂(16) − λ̂_cap| / λ̂_cap ≤ 10 %, with λ̂_cap from the qualified
CAP-CAL. Failure is reported and investigated before freeze; it does not trigger a refit.

**R2.8 Monotonicity.** If the raw μ̂(c) is not non-decreasing in c, the estimate used by L1 and
L1-const is the weighted isotonic (non-decreasing) regression of D_c/τ_c with weights τ_c (pool
adjacent violators; this is the constrained maximum-likelihood estimate for exponential holding
times). The raw values are reported alongside. Declared now, before data.

**R2.9 Levels that fail R2.6 after the DR-4 §5 top-up.** μ̂(c) at such a level is replaced by
linear interpolation between the nearest levels that pass, and the level is flagged. If c = K
fails, L1 and L1-const are reported as not qualified. **[SIGNED 2026-11-14]**

### 2.2 Stationary quantities (presentation and λ_max)

With birth rate λ and death rate μ_n = μ̂(min(n, K)):

- π_n = π₀ · λⁿ / ∏_{j=1..n} μ_j, stable iff λ < μ̂(K); the state space is truncated at the
  smallest n whose remaining tail mass is below 10⁻⁸.
- E[T] = Σ n π_n / λ; E[W] = Σ (n − K)⁺ π_n / λ (Little); E[S] = E[T] − E[W].
- P(W > t) = Σ_{n ≥ K} π_n · P(Erlang(n − K + 1, μ̂(K)) > t).
- P(T ≤ d): tagged-request CTMC. Waiting phase (p, b): p = departures still needed before
  admission (each at rate μ̂(K)), b = arrivals behind the tagged request. Service phase (m, b):
  m = requests in service including the tagged one; the tagged request completes at rate μ̂(m)/m,
  another in-service request at rate μ̂(m)(m − 1)/m (then the head of the b behind is admitted if
  b > 0); an arrival increases b, or m if m < K. Initial state by PASTA from π. P(T > d) by
  uniformization (Braband 1994; Latouche–Ramaswami 1999); the same 10⁻⁸ truncation applies to b.
- λ is the run's planned rate (ρ_nom × λ̂_cap) for the cell.

### 2.3 Scoring (D-E3)

L1 is scored against Q2 by the finite-window empty-start rule of §6, by simulating the same
birth–death chain on the run's planned arrival schedule: arrivals at the planned offsets; while
n requests are present the next departure occurs at rate μ̂(min(n, K)) and removes a request chosen
uniformly among the min(n, K) in service; admission is FCFS. The stationary formulas of §2.2 are
not used for scoring. The difference between the stationary and the finite-window predictions is
reported per load (D-E3 check).

## 3. L1-const — M/M/K, fixed per-channel rate

- μ = μ̂(K)/K per channel, i.e. total intensity k · μ̂(K)/K with k busy channels; a = λ/μ.
- Erlang C: P(W > t) = C(K, a) · e^{−(Kμ − λ) t}; E[W] = C(K, a)/(Kμ − λ); stable iff λ < μ̂(K).
- Scored by the same finite-window simulation as L1 (§6) with μ_n = min(n, K) · μ̂(K)/K.
- L1 and L1-const share μ̂(K); their difference is exactly the load dependence of the service
  intensity below K (H4).

## 4. M3 — conditional service model on K slots (Q1-state)

**R4.1 WP5 is mandatory.** M3 produces FINAL numbers only if the signed WP5 contract reaches
`FROZEN_WP5` (gates G1–G7 unchanged). Otherwise scenario C of DR-1 §5 applies and Table 3 prints
"not evaluated" with the failing gate.

**R4.2 Simulation.** K = 16 slots (or K_est under WP5 G2), FCFS, joint admission of the oldest
waiting requests at each decision, draw once per admission (WP5 F6–F9); out-of-support states
raise and the stratum is reported unsupported (F12). The existing `simulate_state`
(`analysis/main/queue_models.py:409-498`) implements this.

**R4.3 Kernel (D-E6).** ln S = β₀ + β₁ ln(1+L) + β₂ ln(1+N) + β₃ ln C_adm [+ δ ln(1+Q_adm)]
[+ γ ln ρ_nom] + σ ε. Family ∈ {lognormal, gamma, Weibull}, fitted on TRAIN, chosen by CRPS on
SELECTION (D8, unchanged). The task-class indicators are removed (DR-3 R3.6).

**R4.4 Candidate ln ρ_nom.** Added to the candidate set and chosen or rejected by the same D8
rule; never forced. ρ_nom is a design variable of the planned scenario, known before the run, so
it respects the information boundary (P1-A01). Two points must be decided at signature:

1. **[SIGNED 2026-11-14 as proposed] Rows without ρ_nom.** CL-MIX1 and E1 rows have no nominal load. Proposal: candidates
   with ln ρ_nom are fitted on OPEN-DEV TRAIN rows only; all candidates are compared on the same
   OPEN-DEV SELECTION rows, so the CRPS comparison is paired.
2. **[RESOLVED 2026-11-14 — aligned with plan §6]** **Extrapolation.** DEV covers ρ_nom ∈ {0.40, 0.75, 0.92};
   FINAL includes 0.20, outside that range. If ln ρ_nom is selected, its value at prediction time is clamped
   to [ln 0.40, ln 0.92] (the TRAIN range), so no γ is extrapolated; the 0.20 cell is marked "outside the DEV
   load range (clamped)" in Table 3 and Fig. 4 (A-1). The earlier proposal (unclamped extrapolation) is
   withdrawn because it contradicted the plan.

**R4.5 Online and oracle.** Online: N drawn from the frozen hazard (DR-3 R3.5) at admission.
Oracle: N is the realised output length of the same request in the FINAL run, the only extra
information (P1-A01). Online and oracle use common random numbers for ε.

**R4.6 3B recalibration (RQ4; "minimal E5").** The structure frozen on 7B is kept: family,
feature set, K rule, μ̂ estimator, hazard features. θ_H is re-estimated on 3B TRAIN data only
(CL-MIX1-3B, OPEN-DEV-3B; DR-4): μ̂_3B(c), kernel coefficients and σ, hazard coefficients, and the
3B DEADLINE-CAL deadline grid. The 3B parameters are frozen before E5 FINAL-3B is run. The
zero-shot variant (7B parameters applied to 3B) is reported alongside at no extra cost. This
replaces the D9 deferral of "RQ4b" for the recalibrated mode. 3B coverage of the WP5 support
(`n_min` per C_adm level) and of the μ̂ gate is **[DEV]**; a 3B level outside support is reported,
not clamped.

## 5. L0 — secondary reference

**R5.1 Moments (D-E9).** E[S₀] = Σ_m ¼ Ê_m[S] and E[S₀²] = Σ_m ¼ Ê_m[S²] over the four MIX1 marks,
from CL-MIX1 k = 1 TRAIN runs (sequential natural-length execution on MIX1). The plan §6.2 says
"E[S₀] from E1"; E1 is FIXED_LENGTH only after DR-4, so the decision document's source (CL-MIX1
k = 1) applies.

**R5.2 Batching gain.** G = λ̂_cap · E[S₀], reported with a 95 % interval (delta method over the
CAP-CAL estimate and the per-mark means; **[SIGNED 2026-11-14]**). G is the WP5 κ.

**R5.3 κ check consequence (amends WP5 §6).** κ and ρ_MG1 = ρ_nom · κ per E3 load are computed
and reported as signed. The conditional consequence "draft an M/G/K amendment if ρ_MG1 ≥ 1 in at
least 4 of 6 levels" is **superseded**: its purpose was an informative baseline for Q1-state, which
L1-const and L1 now provide at every load. This is an amendment of a signed rule and needs its
own signature line (§11).

**R5.4 Reporting.** One paragraph: G, the load range ρ_nom < 1/G in which M/G/1 has a stationary
solution, and the L0 mean error there; one line on Fig. 2 (A-1). No column in Table 3; no tail or
deadline statement about L0 (headline record A3 stands).

## 6. Scoring rule for every simulated model (D-E1, D-E3, D-E4)

**R6.1 Same window.** Each model is simulated from the empty state on the run's planned
measurement schedule (planned offsets and the run's own prompt marks), 200 replications, seeds
by the existing derivation `SHA256(base_seed|run_id|model_id|queue_model|replication)[:16]`.

**R6.2 Same estimator.** Each replication is summarised by exactly the function used for the
measured run (DR-5 §1): mean of T; Hyndman–Fan type 7 p95 and p99 of T; P(T ≤ d₀) with the number
of attempts as denominator; also mean W and mean S.

**R6.3 Point prediction.** The prediction of a metric for run r is the mean over the 200
replications of that metric. Quantiles of replications pooled together are no longer used as
predictions; they may be reported as diagnostics. This applies to L1, L1-const, M3 and Q1-serial.

**R6.4 Timeout.** A simulated request whose T exceeds the request timeout of the run (300 s,
`[limits] request_timeout_s`) counts as a miss for P(T ≤ d₀) and as unresolved for quantiles,
as on the measured side (D-C7). **[SIGNED 2026-11-14]**

**R6.5 Monte Carlo error.** The MC standard error of each point prediction is reported; the
existing `MC_ERROR_NOT_NEGLIGIBLE` rule (`mc_error_fraction` = 0.10) is kept.

## 7. Reported quantities

- E[W] and E[S] separately for Q2 and every model (descriptive, not tests).
- G with interval; μ̂(c) raw and, if applied, isotonic; X(k) for comparison; |μ̂(16) − λ̂_cap|.
- Stationary minus finite-window prediction for L1 and L1-const per load.
- M3 online and oracle, and the RQ3 decomposition e_len = |e(M3-online)| − |e(M3-oracle)|,
  e_abs = e(M3-oracle).
- L1 versus M3: qualitative only; they differ in two assumptions at once (dynamic sharing vs
  draw at admission; mean intensity vs full conditional law).

## 8. Verification before any GPU run (D-G1, D-G2)

| Check | Pass criterion |
|---|---|
| Exponential-mode event simulation of L1 vs its CTMC (stationary, long horizon) | difference ≤ 2 MC standard errors for E[T], P(W > t), P(T ≤ d) |
| L1-const vs Erlang C | as above |
| Little's law on every simulator | E[n] = λ E[T] within 2 MC SE |
| L1 with K = 1 vs M/M/1 | as above |
| Q1-serial vs Pollaczek–Khinchine | as above |
| M3 with K = 1 and a state-independent kernel vs Q1-serial | identical draws, identical T (existing WP5 G4 reproducer) |
| Synthetic world W1 (LPS birth–death, known μ(c), exponential work) | μ̂(c) within 3 % at every c; L1 `PASS` |
| Synthetic world W2 (K slots, service drawn at admission from a known kernel) | M3 `PASS` |
| Synthetic world W3 (LPS with heavy-tailed lognormal N) | L1 `PASS` on the mean, `FAIL` on p99 at 0.92 (the H1 mechanism) |

The numerical oracle for these checks is the standalone reference implementation produced in
parallel (`paper1_reference_numerics.zip`; link to be added). It is a test oracle only; it does not
replace production code.

## 9. Open values

| Item | Marker | Fixed when |
|---|---|---|
| μ̂(c), c = 1..16 (7B, 3B); D_c, τ_c | [DEV] | freeze record |
| λ̂_cap (7B, 3B) | [CAL] | qualification |
| G and its interval | [CAL]/[DEV] | freeze record |
| K (16 or K_est by WP5 G2) | [DEV] | WP5 re-sign |
| Whether ln ρ_nom and ln(1+Q_adm) are selected | [DEV] | SELECTION (D8) |
| Precision gate form (R2.6) | two tiers: CL levels D_c ≥ 1 600; other c D_c ≥ 200 | signed 2026-11-14 |
| Window, level fallback, timeout handling (R2.3, R2.9, R6.4) | as written | signed 2026-11-14 |

## 10. Consequences for other documents (applied only after signature)

1. Research design §11: add L1-const and L1; Q0 and Q1-serial become L0 (secondary).
2. WP5 contract §6: add a line pointing to R5.3 of this record.
3. Headline record §2.1–§2.2: amended by A-1.
4. Implementation spec `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md`: items S1–S4.

## 11. What this record does not change

- WP5 fields, gates and thresholds; FINAL isolation; the empty-start origin (Gap 8B).
- The S0 identity rule other than its data source (R5.1); the Q0 "mean only" correction (headline A3).
- `mc_replications`, `base_seed`, seed derivation; tolerances; the D8 selection rule.
- Frozen releases, v2/v3 configs, raw data. No code is changed by this record.

## 12. Verification performed for this draft

Read only, baseline branch `feature/paper1-v14-analysis-fixes`, HEAD `f0dab73`:
`analysis/main/queue_models.py` (`:28-67`, `:199-237`, `:409-498`, `:560-680`, `:682-720`, `:836-860`),
`analysis/main/evaluate.py` (`:111-120`), `analysis/main/uncertainty.py` (`:729`),
`analysis/main/service_model.py` (`:295-303`, `:709-731`, `:2344-2400`),
`src/paper1/vllm_admission.py` (`:62-72`, `:216-237`). A search of `src/`, `analysis/` and `scripts/`
for `time_in_state`, `mu_hat`, `birth.death`, `running_count`, `LPS` found no existing μ̂(c) or LPS
code. No test was run.

## 13. Sign-off

| Role | Name | Date | Signature / words used |
|---|---|---|---|
| Researcher — §1–§7 | Thanh (quangtuanitmo18) | | |
| Researcher — amendment of WP5 §6 consequence (R5.3) | Thanh (quangtuanitmo18) | | |
| Supervisor agreement — L1 / L1-const as continuation of the group's line; novelty item 2 | Prof. V.A. Bogatyrev | | |
| Committed after signing (branch, commit) | | | |

## Sign-off (2026-11-14)

- Signed by the researcher (quangtuanitmo18) in chat on 2026-11-14 ("1 kí đi"), before any pilot v4 or campaign v4 run; no v4 data exist.
- Choices made at signature: R2.3 window; R2.6 two-tier gate (r̂(k) half-width rule unchanged); R2.8 isotonic; R2.9 interpolation and flag, c = K failure → not qualified; R4.4 (1) ln ρ_nom fitted on OPEN-DEV TRAIN rows only, paired comparison on SELECTION, (2) clamp to [ln 0.40, ln 0.92]; R5.2 delta method; R6.4 timeout = miss.
- **Supervisor.** Prof. V.A. Bogatyrev replied to the memo of 2026-11-14 (question, hypotheses H1–H4, model set, novelty statement, optional non-Poisson descriptive series): «да, я поддерживаю направление для статьи, жду статью». Items marked [SUPERVISOR] are covered by that reply at the level of direction; changes made after the memo (E6 adopted, R4.12, campaign 109 runs / ≤ 278 000) are reported to him in the next update and do not need re-signature unless he objects.
- **Supersedes.** Where this record conflicts with a record listed in its *Amends* line, this record prevails from 2026-11-14; the amended records are not edited (their signed text and digests stay as committed).
- To be committed verbatim to `docs/decisions/` (same file name); the SHA-256 of this file is listed in `2026-11-14-paper1-v4-signature-record.md`.
