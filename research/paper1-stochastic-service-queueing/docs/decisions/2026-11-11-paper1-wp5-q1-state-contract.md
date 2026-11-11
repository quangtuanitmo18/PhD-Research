# Paper 1 WP5 decision record: Q1-state admission-state contract — 2026-11-11

**Status: SIGNED by the researcher in chat on 2026-11-11 ("Đã ký"). NOT frozen.**
The signature approves the procedure (§2–§4, §6) and the threshold values in F3, F16 and §3
(`n_min`, `δ_blk`, `δ_pre`, `k_sensitivity`), which were chosen in chat the same day ("Dùng đề xuất")
before any DEV number existed. It did not approve the code change proposed in §5 item 1; that change was authorized separately
(§5 item 1, "làm nốt cho tôi đi") and implemented at f74915e, merged to `main` in PR #3 (a5d9f35). The supervisor delegated the no-objection to the
researcher (reported in chat 2026-11-11; see "Supervisor response" at the end).
`q1_state_contract.status` stays `"UNSUPPORTED"` until the gate in §3 is passed and this record
is re-signed with values.
Nothing in this record authorizes a GPU run, a production-code change, or setting
`q1_state_contract.status = "FROZEN_WP5"`. It pre-registers the *procedure* by which the
Q1-state contract will be qualified on development data (TRAIN + SELECTION, "DEV") and
frozen before FINAL is opened. Every value that depends on DEV data is left blank and
marked **[DEV]**; values the researcher has already chosen are marked **[CHOSEN 2026-11-11]**.

- Authority: research design §11.3 (Q1-state), §14 (split isolation), §16 (adequacy and
  escalation gates); P1-A01 §"Main-study gates" item 3 (WP5 propagation); NVIDIA runbook
  §16.1 item 6 (WP5 candidate contract) and §16.2; T9 plan §5.3 and policy field D5;
  T10 plan (uncertainty policy).
- Code baseline read for this draft: branch `feature/paper1-raw-evidence-v13`, HEAD
  `4030dbf` (`analysis/main/queue_models.py`, `analysis/main/service_model.py`,
  `analysis/main/evaluate.py`, `src/paper1/vllm_admission.py`, campaign v2 configs).
  Evidence in this record is **verified by reading code and documents**; no test was run,
  no GPU, download or billable action was performed.
- Related pending Category B records: Gap 7 (deadline tolerance) and Gap 8B (measurement
  origin) have **no** decision record yet; Gap 1 / 6B record is signed with open values.
  Section 6 states how they block this contract.

---

## 0. Why this record exists now

1. Q1-state is the only Model A propagation candidate that represents concurrent
   residency. Q0 and Q1-serial use the isolated single-request law and ignore batching
   by construction (design §11.1–11.2).
2. The simulator already exists (`simulate_state`, `simulate_scenario_state`) and refuses
   to produce numbers unless `q1_state_contract.status == "FROZEN_WP5"` and the simulated
   state stays inside a declared support (`StateSimulationContract`). The gate is in code;
   what is missing is the recorded contract and its DEV evidence.
3. Design §14 (line 435): "All feature selection (including Q_adm), output-length fitting,
   K selection and decision to build Model B use development/model-selection data only."
   Pre-registering the K rule and the acceptance criteria now prevents choosing them after
   seeing results.
4. If the contract cannot be qualified, the design keeps Q1-serial as the baseline and
   reports a limitation (§11.3). Failure of Q0 or Q1-serial alone does **not** trigger
   Model B (§16, line 475). An untested Q1-state therefore weakens any later argument for
   Model B; this record is the instrument that makes that test possible.

## 1. Scope — what this record does and does not decide

Decides (once signed): the field set of the contract, the rule for each field, the DEV
qualification gate, the decision rule after the gate, and the ordering against other
pending amendments.

Does not decide or change:

- Q0 / Q1-serial definitions, the S0 identity, any estimator, threshold or split.
- Frozen release `outputs/releases/2026-11-02-transfer-bundle-v12/`, campaign configs,
  raw data, historical bundles.
- Gap 7 or Gap 8B (own records required; see §6).
- Model B activation (own record, §16 of the design).
- Any claim that Q1-state is adequate. Adequacy is an outcome of the gate, not of this text.

## 2. Contract fields

The frozen contract is the mapping `QueuePolicy.q1_state_contract` (schema in
`service_model.py:303–411`, consumed in `queue_models.py:650–702`). Fields the code reads
are listed first; fields the design requires but the code does not validate are listed
after and must be carried in the same mapping so that `contract_sha256` binds them.

| # | Field (key) | Rule proposed in this draft | Source | Fixed now / open |
|---|---|---|---|---|
| F1 | `status` | `"UNSUPPORTED"` (or the code-accepted alias `"UNSUPPORTED_UNTIL_WP5"`) until every gate in §3 passes; then `"FROZEN_WP5"`. No other value. | code | fixed |
| F2 | `K` (resident capacity) | **Primary candidate: configured engine ceiling `max_num_seqs = 16`** (all campaign v2 configs). Recorded as `k_origin = "CONFIGURED"`. It becomes `"ESTIMATED"` only under rule G2 in §3; it is **never** chosen by minimizing SELECTION error. | design §11.3 line 350; runbook §16.1 item 6 | value **[DEV]** (16 unless G2 fails) |
| F3 | `max_supported_c_adm` | Largest `c` such that **every** level `1..c` has at least `n_min` completed `NATURAL_EOS` TRAIN rows with that post-decision `c_adm` (contiguous coverage; no gaps). Computed from the rows actually used to fit the SELECTION-winning admission-online kernel. Must be ≤ `K`. The code default `16` is a placeholder, not evidence, and is never used as the frozen value. | design §11.3 line 352 ("calibration must cover the state support used by simulation") | value **[DEV]**; `n_min = 100` **[CHOSEN 2026-11-11]** (the same floor the runbook §16.2 uses for residual strata) |
| F4 | `max_supported_q_adm` | `null` if the SELECTION winner does not use `q_adm` (`uses_q_adm == False`). Otherwise the same contiguous-coverage rule on `q_adm` with the same `n_min`, starting at level 0. | design: queue length is a candidate covariate, not forced (§"Locked interpretation" in P1-A01) | value **[DEV]** |
| F5 | `state_subset` | `["c_adm"]` or `["c_adm", "q_adm"]`, equal to the feature set of the frozen SELECTION winner. The kernel used by Q1-state **is** that winner; no refit, no extra feature. | design §11.3 ("chosen state subset") | **[DEV]** (determined by the frozen winner) |
| F6 | `event_order` | `DEPARTURES_ARRIVALS_JOINT_ADMISSIONS` (QueuePolicy default). | design §11.3 rule 1 | fixed |
| F7 | `tie_rule` | `PLANNED_OFFSET_THEN_REQUEST_ID` with the phase-rank prefix (`0-WARMUP-…` before `1-MEASUREMENT-…`) introduced by the Gap 8A fix. | design §11.3 rule 1; report Gap 8A | fixed |
| F8 | admission semantics | Joint admission of the oldest waiting requests into all free slots in one decision; `C_adm` = post-decision resident count, `Q_adm` = remaining waiting count, shared by all requests admitted in that decision. | design §11.3 rule 2; `simulate_state` lines 430–454 | fixed |
| F9 | draw rule | One duration draw per admission from the frozen admission-online kernel at the **simulated** post-decision `(C_adm, Q_adm)`: draw `N` from the frozen length PMF, then `S | N, z_sim`. No resampling, no retrospective change of departures. | design §11.3 rules 3–4; T9 §5.3 | fixed |
| F10 | preemption / KV admission | **Not simulated.** The slot model assumes capacity is bounded by the sequence count only. Measured preemption and KV-memory admission blocking are reported as limitations under rule G2/G7 in §3; they never alter the simulator. (Design line 122: waiting after preemption is part of `S`, so the fitted kernel absorbs it on average; the slot dynamics do not.) | design §11.3 line 350 | fixed |
| F11 | `initial_condition` | `FINITE_WINDOW_EMPTY_START`: the measurement origin is the drained empty state verified by `drain-evidence.json`; no warm-up prefix in the main pipeline. Decided by the Gap 8B record (`2026-11-11-paper1-gap8b-measurement-origin-amendment.md`, option 8B-1, signed 2026-11-11) and implemented at commit `ced2b22`. | runbook §7 (drain then empty start); Gap 8B record §4 | fixed (signed, implemented) |
| F12 | out-of-support policy | Any simulated post-decision state with `c_adm > max_supported_c_adm` (or `q_adm > max_supported_q_adm` when set) raises `UnsupportedStateError`; the whole stratum is reported as `UNSUPPORTED_STATE_OUT_OF_SUPPORT` with the first offending state. **No clamping, no partial number, no silent fallback to Q1-serial.** | T9 §5.3; `simulate_state` lines 436–443 | fixed |
| F13 | applicable arrival modes | `POISSON_RHO` and `PERIODIC_POISSON` only. `SEQUENTIAL`, `CONCURRENCY_CAP`, `CLOSED_LOOP` return `NOT_APPLICABLE`. Consequence: FINAL cells S01–S04 (sequential and closed-loop) receive **no** Q1-state prediction. | `simulate_scenario_state` lines 673–693 | fixed |
| F14 | uncertainty procedure | `mc_replications = 200`, `base_seed = 20261013`, seed derivation `SHA256(base_seed|run_id|model_id|"Q1-state"|replication)[:16]`. Report `mc_se_wait_s`, `mc_se_total_s` and the per-run quantile MC spread; `MC_ERROR_NOT_NEGLIGIBLE` forces `INCONCLUSIVE`. Comparison to Q2 uses the T10 paired hierarchical bootstrap (2 000 repetitions, whole runs then 100-request blocks, sensitivity 50/200) and the §16 thresholds: mean ≤ 10 %, p95 ≤ 15 %, p99 ≤ 20 % relative, deadline ≤ 0.05 absolute; an interval that straddles a threshold is `INCONCLUSIVE`; near-zero waiting references use the absolute convention of runbook §16.2 (1 ms mean/p95, 2 ms p99). | QueuePolicy defaults; T10 plan; design §16 | fixed (thresholds unchanged) |
| F15 | `calibration_provenance` | List of digests that identify what the contract was qualified against: `train_split_sha256`, `selection_split_sha256`, `selection_run_ids`, `fitted_model_sha256` (SELECTION winner + length model + S0), capacity-workload fingerprint (`qualification/capacity-workload-<model>.json`), admission receipt schema (`paper1-vllm-admission-receipt-v2`), `environment/nvidia/release.json` digest, and the SHA-256 of the signed version of this record. | T9 field D5; design §11.3 ("calibration provenance") | **[DEV]** |
| F16 | `k_origin`, `k_sensitivity` | `k_origin ∈ {"CONFIGURED", "ESTIMATED"}`; `k_sensitivity` = the pre-declared sensitivity set reported on SELECTION only `{8, 12, 16}` **[CHOSEN 2026-11-11]**. Sensitivity results are reported; they never change the frozen `K`. | design §11.3 ("record whether configured or estimated … and sensitivity") | fixed |
| F17 | `contract_sha256` | SHA-256 of the canonical JSON (sorted keys, no whitespace, UTF-8) of the mapping with `contract_sha256` removed. Code only checks the 64-hex format; the canonicalization rule is fixed here and implemented later. | `service_model.py:406–409` | fixed |

## 3. Pre-registered DEV qualification gate

"Confirmed on DEV data" means every condition below is met using TRAIN and SELECTION
records only. FINAL records are never read for any of them. Each condition names the
evidence artifact that must exist before `status` can change.

| Gate | Condition | Pass criterion | Evidence artifact | Data |
|---|---|---|---|---|
| **G1 — Telemetry qualified** | The admission collector used in the DEV campaign is qualified: receipt v2 validates; running/waiting set identities join to request IDs; A/B/C overhead gate of the runbook passed; no `CLIENT_ONLY` rows enter the kernel fit. | All qualification checks `PASS`; zero unjoined admission events in DEV runs. | `qualification/*.json`, admission receipts, raw-evidence v13 sidecars | E0 + DEV |
| **G2 — K semantics** | Across all DEV open-loop cells (RHO040/075/092, seeds 11/29/47/61/79): (a) the measured running-set size never exceeds the configured ceiling; (b) the fraction of scheduler decisions that leave a request waiting while fewer than `K` requests are running (KV-memory or other non-count blocking) is at most `δ_blk`; (c) the fraction of measurement attempts with `preemption_count > 0` is at most `δ_pre` in every cell. | (a) holds and (b), (c) hold → `k_origin = "CONFIGURED"`, `K = 16`. If (b) fails → `k_origin = "ESTIMATED"`, `K_est` = the maximum post-decision running-set size observed in DEV open-loop cells, and this record is re-signed with the value before freeze. If (c) fails in a cell → that regime is declared out of scope for Q1-state (limitation), not simulated. | admission traces (running/waiting/preempted IDs), per-cell summary table | DEV |
| **G3 — State support coverage** | `max_supported_c_adm` (and `_q_adm`) computed by rule F3/F4 from the kernel's TRAIN rows. A dry run of `simulate_state` on every SELECTION open-loop schedule with the frozen kernel visits no state outside the support. | Out-of-support count = 0 in every SELECTION cell. A cell that hits out-of-support is excluded from the Q1-state scope **before** FINAL and recorded as a limitation; support is never widened by clamping. | support table per level `c` with row counts; dry-run report per cell | TRAIN (support), SELECTION (dry run) |
| **G4 — Reduction** | With `K = 1` and the state-independent S0 kernel, Q1-state reproduces Q1-serial exactly on a campaign-valid `POISSON_RHO` scenario built through `build_queue_scenario`. | Reproducer `test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario` passes (not xfail) on the frozen code commit, after the Gap 8B decision is implemented. | pytest log with commit hash | synthetic fixture |
| **G5 — Transport (SELECTION adequacy)** | Q1-state predictions on the SELECTION seeds (47, 61, 79) of RHO040/075/092, with the frozen `K` and kernel, compared to measured Q2 under F14. | Every §16 metric labelled `PASS` in the declared region, with no blocking uncertainty flag. `FAIL` or `INCONCLUSIVE` on any metric → not frozen (see §4). The SELECTION comparison is done **once** with the pre-declared `K`; the sensitivity set is reported alongside but does not re-select `K`. | SELECTION adequacy report (`evaluate_selection_adequacy`, pipeline abstraction `Q1-state`) regenerated deterministically and verified | SELECTION |
| **G6 — Drift and accounting** | Per SELECTION cell: simulated completion count equals the number of measurement attempts; simulated waiting count shows no unbounded growth over the finite window; measured completion accounting (completed / failed / unresolved) is reproduced in scope. | No cell with simulated backlog growing monotonically over the last half of the window; completion counts match. | drift table per cell | SELECTION |
| **G7 — Blocking records closed** | Gap 8B record signed and implemented (fixes `meas_origin_s`): **done, commit `ced2b22`**; Gap 7 record signed and implemented (deadline rule): **done, commit `ced2b22`**; Gap 1 / 6B open values filled and implemented (changes the length PMF and therefore `fitted_model_sha256`): **still open**. | All three recorded in `docs/decisions/` with the code commit named. | decision records | Gap 1 / 6B pending |

Thresholds **[CHOSEN 2026-11-11]**, fixed before any DEV number was inspected:

| Threshold | Value | Meaning | Rationale |
|---|---|---|---|
| `n_min` | 100 | Minimum completed `NATURAL_EOS` TRAIN rows per `c_adm` level (and per `q_adm` level when used) for that level to count as supported. | Same floor as the runbook §16.2 residual-strata rule; below it a per-level kernel fit has no usable tail. |
| `δ_pre` | 0.01 | Maximum fraction of measurement attempts with `preemption_count > 0` in any DEV open-loop cell. | The slot model never re-fills a preempted slot; 1 % is a declared tolerance, not a measured bound; above it the regime is reported as a limitation. |
| `δ_blk` | 0.05 | Maximum fraction of scheduler decisions that leave a request waiting while fewer than `K` requests are running. | Above 5 % the sequence-count ceiling is not the binding capacity and `K` must be estimated (G2). |

These values are design choices, not estimates; changing any of them after DEV data exist
requires a versioned amendment and a fresh SELECTION comparison.

## 4. Decision rule after the gate

| Outcome | Action | Consequence for Model A / Model B |
|---|---|---|
| G1–G7 all pass | Fill F2–F5, F11, F15, F16; compute F17; set `status = "FROZEN_WP5"`; re-sign this record with the values and the code commit; open FINAL for the Q1-state pipeline. | Model A is evaluated on FINAL with `pipeline_abstraction = "Q1-state"`; Q0 and Q1-serial remain reported baselines. |
| G1, G2 or G3 fails | `status` stays `"UNSUPPORTED"`; Q1-serial remains the baseline; the failing condition is reported as a limitation of this study's measurement or support, **not** as evidence against request-level modelling. | Model B gate is **not** evaluated on this basis (design §16 line 475: support and admission-rule defects must be excluded first). |
| G5 = `FAIL` on repeated seeds or adjacent regimes, with G1–G3 passing | `status` stays `"UNSUPPORTED"` for FINAL. Open a separate Model B gate record per design §16 (lines 475–479) with the pre-declared primary improvement metric. | This is the only path on which the argument for Model B is strong: the best request-level candidate was tried and failed systematically with support and telemetry verified. |
| G5 = `INCONCLUSIVE` | Not frozen. One additional OPEN-DEV collection may be planned (new seeds, same cells), versioned as an amendment; FINAL is never used to resolve it. | Report the region as inconclusive. |
| G6 fails | Not frozen; investigate finite-window / drift semantics; report. | — |

The record is re-signed at most once with values. A second re-sign requires a new
reserved SELECTION set (design §14).

## 5. Open discrepancies found while drafting (need a decision)

1. **Code ties Q1-state to a `_q` winner.** `evaluate.py:3977–3980` and `:5373–5376`
   set `q1_state_active = win_m.uses_q_adm and status == "FROZEN_WP5"`. The design allows
   a `c_adm`-only state subset (§11.3; P1-A01 "queue length is an ablation candidate, not
   a forced predictor"). As written, a SELECTION winner without `q_adm` can never run
   Q1-state even with a frozen contract. Options: (a) require the contract's `state_subset`
   to include `q_adm` (over-restrictive; conflates covariate choice with queue
   abstraction); (b) change the activation condition to `status == "FROZEN_WP5"` alone
   and let F5 carry the subset. **Draft recommendation: (b)**, as a Category B change
   because it alters which abstraction FINAL is scored under. Requires explicit
   authorization before any edit to `analysis/main/`.
   **Decided 2026-11-11: option (b)**, authorized by the researcher in chat ("làm nốt cho
   tôi đi"). `evaluate_selection_adequacy` and `verify_selection_adequacy_report` now
   activate Q1-state on `q1_state_contract.status == "FROZEN_WP5"` alone; the frozen
   winner's feature set (with or without `q_adm`) is the state subset F5. A regression
   test (`TestWp5ActivationCondition`) pins this; see the commit on
   `feature/paper1-gap7-gap8b-implementation` dated 2026-11-11.
2. **`calibration_provenance` is not validated by code.** `service_model.py:380–411`
   checks only `K`, `max_supported_c_adm`, `max_supported_q_adm`, `contract_sha256`.
   F15 is therefore enforced only through F17 and this record until a validator exists.
   **Update 2026-11-11:** `analysis/preregistered/wp5_contract.py` provides
   `compute_contract_sha256` (the F17 canonical rule) and `validate_frozen_wp5_contract`
   (F2–F5, F15–F17 incl. the provenance keys), with tests. It is not wired into
   `QueuePolicy` (release-tracked); the freeze step must call it explicitly.
3. **`StateSimulationContract.max_supported_c_adm = 16` default.** A default, not
   evidence. The frozen value comes only from rule F3.
4. **Preemption vs slot semantics.** The vLLM 0.25.0 collector records `PREEMPTED` and
   `READMITTED` events; the kernel absorbs post-preemption waiting into `S` (design line
   122) while the slot model never frees and re-fills a slot. G2(c) bounds how much of
   this the contract tolerates; the bound is the researcher's call.
5. **Closed-loop FINAL cells get no Q1-state number.** F13 is a code fact; the
   manuscript must say so rather than imply full coverage.

## 6. Ordering against pending work

```
Gap 1 / 6B open values  ─┐
Gap 7 record + fix       ├─► refit on TRAIN, select on SELECTION ─► fitted_model_sha256
Gap 8B record + fix     ─┘                                              │
                                                                        ▼
real-prompt workload no-objection ─► DEV campaign (E0, CAP-CAL, OPEN-DEV) ─► G1–G6 ─► freeze
```

- Gap 8B (signed 2026-11-11, option 8B-1) must be implemented before G4 and G5: it defines
  where measurement time starts, which is the alignment between Q1 predictions and Q2.
- Gap 1 must precede the kernel fit: it changes the length PMF, hence every draw in F9 and
  every digest in F15.
- The workload amendment (`feature/paper1-workload-pool`) changes the prompt bank; every
  DEV number in this record must come from the workload named in F15. Nothing qualified
  on the synthetic v2 bank carries over.
- **Pending check before G5 — baseline informativeness (κ check).** Added 2026-11-11
  after the signature, agreed in chat ("oke đồng í"); it is a pre-registered check, not a
  new gate, and changes no field, threshold or decision rule above. Confirm it at the
  values re-sign.
  - Compute `κ = λ_cap_hat · Ê[S0]`, with `λ_cap_hat` from the qualified CAP-CAL of the
    workload named in F15 and `Ê[S0]` from the frozen S0 fit (SEQUENTIAL TRAIN rows only).
    Then `ρ_MG1 = rho_nom · κ` for each E3 level `rho_nom ∈ {0.20, 0.40, 0.60, 0.75, 0.85, 0.92}`.
    No SELECTION or FINAL record is read.
  - Why: `rho_nom` is normalised by the batched engine capacity (methodology revisions D6),
    while Q0 and Q1-serial use the isolated law S0. If `ρ_MG1 ≥ 1` in most cells, Q0 has no
    stationary mean there and Q1-serial backlogs over the window, so Q1-state would be
    compared against no informative baseline.
  - Rule **[CONFIRMED 2026-11-11 by delegation: researcher in chat, "quyết hết cho tôi đi"]**: if `ρ_MG1 ≥ 1` in at least 4 of the 6 E3
    levels, draft a Category B amendment adding an M/G/K baseline with the isolated S0
    kernel at the frozen `K` (Q1-state with a state-independent kernel), and sign it
    **before** any Q1-state SELECTION number (G5) is inspected. Otherwise keep the current
    baselines unchanged and report `κ` and the per-level `ρ_MG1` in the manuscript.
  - Timing: computed once, after the S0 freeze and CAP-CAL, before G5. Deciding after
    seeing G5 or FINAL results is not allowed.

## 7. What can be done now without GPU data

- Sign the procedure (this record); `n_min`, `δ_blk`, `δ_pre`, `k_sensitivity` are filled.
- Decide discrepancy 1 and, if (b), authorize the one-line activation change with a test.
- Write the Gap 7 and Gap 8B decision records (separate files).
- Add offline tests for F7/F8/F12/F17 against synthetic scenarios (no methodology
  change: they pin behaviour the code already has, plus the canonical hash).

## 8. Verification performed for this draft

Read-only. Files read: research design §11, §14, §16; P1-A01; runbook §16; T9 plan
§5.3 and policy block; T10 plan §3–5; `analysis/main/queue_models.py` (lines 15–135,
376–470, 640–800); `analysis/main/service_model.py` (lines 290–420, 694–712);
`analysis/main/evaluate.py` (lines 3960–4000, 5360–5400); `src/paper1/vllm_admission.py`
(header and event kinds); `configs/nvidia-campaign-v2-{dev,main,final}.toml` cell tables;
`reconciliation_and_gap_audit_report.md` §3, §4.8, §7.5. No pytest, ruff or graphify
command was run for this draft; no claim here rests on a test result.

## 9. Sign-off

| Role | Name | Date | Signature / note |
|---|---|---|---|
| Researcher | Thanh (quangtuanitmo18) | 2026-11-11 | Signed in chat ("Đã ký"); procedure and thresholds |
| Supervisor no-objection | Prof. V.A. Bogatyrev | 2026-11-11 | delegated to the researcher (as reported by the researcher in chat); treated as no-objection |
| κ check rule (§6, pending check before G5) | Thanh (by delegation) | 2026-11-11 | Rule confirmed as written ("quyết hết cho tôi đi"); decided before any DEV number exists |
| Values filled (re-sign) | | | commit: |

## Supervisor response (recorded 2026-11-11)

- **Source:** the researcher's statement in chat on 2026-11-11, quoted verbatim: "b tự quyết đi, thầy bảo
  tự quyết" (on the real-prompt workload amendment) and "oke" (on sending this record together with
  the other signed records for the same no-objection). This is *as reported by the researcher; it is
  not the supervisor's own words*, and no verbatim supervisor text exists. The form of the exchange was
  not stated.
- **Interpretation:** the supervisor delegated the decision to the researcher. Consistent with §4 of
  `2026-11-10-paper1-real-prompt-workload-amendment.md`, the delegation is treated as the no-objection
  this record required, and the researcher's signature above stands as the decision.
- **Not confirmed:** whether the supervisor read this record; its content remains to be communicated
  to the supervisor and is reported in threats to validity regardless.
