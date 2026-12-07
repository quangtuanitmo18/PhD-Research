# Pre-S11 red-team audit, Phase 1 (read-only), 2026-12-07

- **Scope:** items C3, C1, C2, C4, C5 (incl. M3, M1), C6 from the external red-team review, with the advisor's additions of 2026-12-07 (blocking items first; verify, do not copy; existing scripts only, except the `*_q` DES probe).
- **What was done:** read code at `feature/paper1-main-campaign-code` HEAD `fe9db92`, signed records on `feature/paper1-v4-run-limits`, and ran read-only diagnostics on the Pilot 2 extract (`~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001`, **PILOT_ONLY**). Fits used TRAIN rows; SELECTION rows were used for checks only. No FINAL prompt, inventory or data was opened (the C5.4 pool replay used counts from the coverage report and fake ids). No signed record, `src/paper1/` or `analysis/` file was changed. Nothing billable.
- **Evidence status:** engineering/pilot evidence only. Pilot 2 has one SELECTION seed per load and short runs, so every pilot-based number here is a point diagnostic, not a gate outcome.
- **Scripts and outputs:** `scripts/<item>/`. Commands are in each item's section. Python: main `.venv` (3.12), `PYTHONPATH=src:.`, run from the Paper 1 directory.
- Tags: **[RUN]** verified by running, **[READ]** read in code/records, **[INF]** inferred.

## 0. Corrections to the task text (verify, do not copy)

| Task text | Actual |
|---|---|
| `MIN_COMPLETIONS_AT_K` at `service_rate.py:42` | `MIN_COMPLETIONS_CL_LEVEL = 1600` at `analysis/main/service_rate.py:27` (gate `:308-309`), signed in DR-2 R2.6 (`dr2:77-86`) |
| CL-MIX1-3B K16 has `Exp(5 ms)` think time | Production closed loop has no think time (`src/paper1/nvidia_runtime.py:9298-9325`); `Exp(5 ms)` exists only in the Plan D simulation world (`plan D:664`) |
| CAP-QUAL is "1 × 1,600 completions" | 1 600 is the D16 target (completions at exactly 16 in flight); a replicate sends ~1 760–1 800 attempts |
| `evaluate_selection_adequacy` at `evaluate.py:4758-5333` | `evaluate.py:4345-5375`; decision `:5314-5332` |
| Residual rule makes the cell `FAIL` | It makes the cell `INCONCLUSIVE` (`uncertainty.py:1536-1553`), needs ≥ 2 replicate runs per stratum (`:66-71`); the report field is still named `"FAIL"` (`evaluate.py:4926`, `:5309`) |
| `wp5_contract.py` in `analysis/main/`; raise in `simulate_scenario_state` | `analysis/preregistered/wp5_contract.py`; the raise is in `simulate_state` (`queue_models.py:482-488`) |
| M8 on FINAL is DR-4 §5 | DR-4 §4 row `:113` (from DR-3 R3.11); §5 is coverage gates |
| Plan D line refs into `service_model.py` | stale after shifts (`select_service_family_v4` `:1964`, `log_rho_nom` `:140-150`, `RHO_NOM_CLAMP` `:125`, candidate-failure catch `:1996-2005`, `REQUIRED_ANALYSIS_SOURCE_FILES` `:82-89`) |

## 1. Blocking items (decide before the release cut, item 12)

Pricing: A100 SXM Secure 2.19 USD/h (tier addendum `:4`, `:68`). Signed rev 4 §6A.6: 120.2 h / ≈263 USD expected; caps DEV collect 56.7 h, estimate 5.3 h, whole rental 174.6 h / ≈382 USD. Durations from the signed cost model (`sample-size-planning-2026-12-04/scripts/cost_model.py`, ov = 0; predicts the pilot OPEN-DEV-3B run at 695 s vs 658 s measured) with the pilot 3B λ̂_cap 2.4228 rps. Script: `scripts/blocking/price.py`, `per_run_dc.py`. [RUN]

| Item | Verdict | Added GPU | Added USD | Caps | Category / clauses |
|---|---|---|---|---|---|
| **B1 = C1 2c Option A**: OPEN-DEV-3B at E5 loads | Confirmed: one cell RHO075 (`configs/nvidia-campaign-v4-dev-3b.toml:146-157`; DR-4 `:42`); E5 at 0.40 and 0.85 (`final.toml:170-194`; DR-4 `:43`) | expand (0.75 + 0.40 + 0.85, 2 seeds each, 2 000/run): +1.98 h; split (0.40 + 0.85 replace 0.75): +1.26 h | +4.33 / +2.75 | inside (DEV collect 45.6 / 44.9 of 56.7 h; rental ≈122 of 174.6 h) | B: DR-4 §1 `:42`; sample-size §2 counts (contract `:1053-1054`); the DEV-3B digest under config-digest note A′; config ⇒ new image |
| **B2 = C5.1**: CAP-QUAL `replicates = 2` | Confirmed: one replicate (seed 1101) sets every open-loop λ in DEV and FINAL (`nvidia_capacity_qualification.py:520-542`; `nvidia_calibration.py:563`, `:644`); R2.7 tolerance 10 % (`service_rate.py:29`; DR-2 `:88-89`). Pilot R2.7 gap: 3B 8.50 % (9.82 % vs seed 1101 alone; μ̂(16) on only 192 events, ±14 %), 7B 1.08 %. Replicate difference 3B 2.41 %, 7B 0.90 % | +32 min measured, ≈0.9 h with overhead | +1.2 to +2.0 | inside (estimate 2.65 + 0.9 of 5.3 h) | B: the uniform-cap replicates rule (pilot 2, others 1) and pre-DEV note §3 (S6 pairs seed 1101 only). Side effects: difference > 5 % stops (`CAPACITY_REPLICATES_DISAGREE`), > 3 % raises qualification size to 3 200 |
| **B3 = C5.2**: 3B D16 ≥ 1 600 | Risk refuted. Measured share of completions at c = 16: 3B CAP-QUAL 0.95; 7B K16 0.976–0.980. Projected D16 ≈ 2 060–2 120 from K16-3B alone, ≈ 2 200–3 300 with OPEN-DEV-3B | raising K16-3B to 1 500/seed: +8 min | +0.29 | inside | B (DR-4 `:41`); **not needed** |
| **B4 (new)**: 3B gate at c = 12 | Defect: one `CL_LEVELS = (1, 2, 4, 8, 12, 16)` for both models (`service_rate.py:26`), but CL-MIX1-3B has no K12 cell (`dev-3b.toml` K01/K02/K04/K08/K16; DR-4 `:41`). Expected 3B D12 ≈ 440 ⇒ μ̂_3B(12) interpolated and flagged (R2.9); `mu_precision_gate` (`coverage_gates_v4.py:72-78`) would ask for a top-up at a cell that does not exist | (a) 0; (b) +22 min | (a) 0; (b) +0.8 | inside | B either way: (a) rule 3B levels {1, 2, 4, 8, 16} (wording of DR-2 R2.6); (b) add CL-MIX1-3B K12 2 × 1 000 (DR-4 `:41` + contract) |

Taken together (B1 expand + B2 + B4 b): ≈ +3.2 h, ≈ +7 USD, still inside every signed cap.

## 2. Verification table

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| C3.1 | G5 sub-gates after pre-DEV §1 | Confirmed with corrections (§3) | `evaluate.py:4345-5375`, `uncertainty.py:24-71` |
| C3.1b | pre-DEV §1 (p99 removed) is implemented | **Refuted — not in code**: `uncertainty.py:50` still lists `E3:0.75` as a tail cell, `evaluate.py:5323` requires a tail open cell, p99 in `lbl_map` `:5190`. G5 cannot reach PASS at HEAD | [READ], re-checked |
| C3.2 | An eligible 7B kernel fails G5 on Pilot 2 | Confirmed as point estimates (§3) | [RUN] `scripts/c3/` |
| C3.3 | G5 ≠ PASS ⇒ no FROZEN_WP5 ⇒ no M3 in Table 3 ⇒ H2 NOT_TESTED, RQ3 empty | Confirmed, every link (§3) | [READ] |
| C3.3b | Scenario B is reachable | Refuted in practice: a high-load M3 failure is caught by G5 at 0.92 first ⇒ Scenario C | [INF] |
| C3.4 | P(G5 = PASS) already computed | Refuted: computed nowhere; Plan D Task 16 omits it though pre-DEV `:48` requires it | [READ] |
| C1.1 | Families passing mean preservation | 4 of 12 raw (lognormal/gamma × _rho/_rho_q); Duan smearing adds none. **Row-set dependent**: with `train_rho` including the pilot LONG run (C3 probe) lognormal_rho_q fails (upper 1.031) | [RUN] `scripts/c1/`, `scripts/c3/` |
| C1.1b | Pooling across loads inflates the interval | Confirmed (≈ 3.2× for non-ρ kernels) and it **masks** a single-load bias (+3.3 % at 0.40 would pass at the 9-run design) | [RUN] |
| C1.1c | The pooled interval is what a signed record says | Refuted: spec S5 (`docs/plans/2026-11-14-paper1-v4-model-layer-spec.md:230-236`, unsigned) says "per-seed t"; code computes per-run | [READ] |
| C1.2a | 3B stage names give 0 rows under Plan D Task 1 filters | Confirmed (0/0 rows); `select_service_family_v4([])` returns `NOT_QUALIFIED` **silently** (catch `:1996-2005`) | [RUN] |
| C1.2b | `rho_target` None ⇒ ValueError in `log_rho_nom` | Confirmed; also for 7B today: `model_rows` emits no `rho_target` at all (`analysis/adapter/model_rows.py:62-81`) | [RUN] |
| C1.2c | Single 3B load ⇒ γ_ρ unidentified, ridge → 0 | Confirmed: γ̂_ρ ≈ 1.2–1.3e-8 for all 6 `_rho` kernels; fit identical to the non-ρ kernel; 7B γ̂ 0.089–0.112 (S(0.85)/S(0.40) 1.07–1.09). No flag raised | [RUN] |
| C2.1 | F4 requires `max_supported_q_adm`; `g3_support` omits it; F12 no clamp | Confirmed (WP5 `:77`, `:85`, `:102`; `wp5_gates.py:279-296`; `queue_models.py:482-488`). **New defect:** a contract with `max_supported_q_adm = None` skips the q check (`queue_models.py:689-694`) ⇒ a `*_q` winner frozen today simulates with no q bound | [READ], re-checked |
| C2.2 | F4 support on Pilot 2 / DEV | Pilot 2 TRAIN: 4 with the pilot-only LONG run, 0 without. DEV projection ≈ 6 (upper 7) | [RUN] `scripts/c2/` |
| C2.3 | DES exceeds support; feedback shifts p99 | Confirmed: all 4 cells raise in replication 0 at q_max = 4; simulated q reaches 20–33. δ = 0.018 shifts p99 T by +7.8 % / +4.0 % (oracle/online) at 0.85 and +13.6 % / +8.5 % at 0.92 (R = 200, MC SE ≤ 0.07 s); widens the oracle–online gap (RQ3) | [RUN] |
| C4.1 | Per-L_bin hazard bias | Confirmed: E_online[S] bias on SELECTION OPEN-DEV +11.4 / +7.9 / −19.7 / −12.2 % (bins 64/256/1024/4096), −5.7 % overall | [RUN] `scripts/c4c5c6/` |
| C4.2 | TRAIN empirical PMF does better out of sample | Confirmed: +3.6 / −2.7 / −7.0 / +4.5 %, −0.7 % overall | [RUN] |
| C5.3 | K01 seeds 11 and 29 serve the same TRAIN prompts | Confirmed, by signed design (R3.11 note §2): 0.90–1.00 of seed-29 requests re-serve seed-11 prompts. DR-1 H1b (`dr1:81`) signs a request bootstrap; code matches (`h1b_scv1.py:31`, `:36`). Pilot cannot show the CI effect (one TRAIN K01 seed); all-duplicated bound: cluster CI 1.44× wider, still far below 1 | [RUN] |
| C5.4 | 4096|FINAL wrap-around without reshuffle; frozen | Confirmed: 292 prompts, ≈ 10 cycles per RHO092 run; sequences pinned by `run_inventory_sha256` in the manifest (`seeded_order_per_bin_split_cycling`, `repeated_prompts_within_split: true`) ⇒ documentation item | [RUN] counts only |
| C6.1 | S7 wiring deferred in a circle | Confirmed: Plan C `:733`, `:789`, `:819` → item 17; Plan D `:831` → item 15; `s7_report` is called only by tests | [READ] |
| C6.2 | M8 on FINAL unassigned | Confirmed: in no plan and no code; sample-size §8 `:905` "open" | [READ] |
| C6.3 (new) | S7 modules are outside the code hash | `REQUIRED_ANALYSIS_SOURCE_FILES` (`service_model.py:82-89`) lacks `s7_capacity_sensitivity.py`, `diagnostics_v4.py`, `measurement_checks_v4.py`, `measurement_report_v4.py`, `service_rate.py` | [READ], re-checked |

## 3. C3 — G5 in detail

Sub-gates per cell (RHO040/075/092), after pre-DEV §1:

| # | Sub-gate | Rule | file:line |
|---|---|---|---|
| 1 | service_mean (observed S vs online E[S]) | relative ≤ 0.10, interval-based | `evaluate.py:4933-4945`, `:5187` |
| 2 | mean T (Q1-state) | relative ≤ 0.10 | `:5046-5059`; `uncertainty.py:36-48` |
| 3 | p95 T | relative ≤ 0.15 | `:5061-5073` |
| 4 | deadline at each grid d | absolute ≤ 0.05; INCONCLUSIVE if censoring bounds disagree | `:5090-5134` |
| 5 | coverage_80 | bootstrap interval of (cov − 0.80) inside ±0.05 (not the point estimate) | `:4544-4555`, `:4947-4956` |
| 6 | coverage_90 | same, ±0.05 around 0.90 | `:4957-4966` |
| 7 | residual, C_adm axis | ≥ 2 runs, same sign, |bias| > 0.10, n ≥ 100, adjacent levels ⇒ INCONCLUSIVE | `:4904-4931`; `uncertainty.py:1556-1594` |
| 8 | residual, ρ axis (mean_wait_s, mean_total_s) | same rule | `:4751-4798` |
| 9 | p99 | NOT_TAIL_CELL per pre-DEV §1 — **not in code** | `:5135-5158` |
| 10 | structural | ≥ 3 runs/cell, ≥ 2 000 completions in **every** run, block-size sensitivity downgrade, MC error | `uncertainty.py:24-28`, `:1146-1157`; `evaluate.py:5966-5973` |

Pilot 2 probe [RUN] (TRAIN fit: 6 820 rows, `_rho` on 6 160 OPEN-DEV rows; SELECTION: seed 47; 50 MC reps instead of 200):

| Kernel / load | ES err | cov80 | cov90 | E[W] rel | mean T rel |
|---|---|---|---|---|---|
| lognormal_rho 0.40 | −0.054 | 0.864 | 0.941 | (< 1 ms) | −0.053 |
| lognormal_rho 0.75 | −0.044 | 0.886 | 0.945 | −0.71 | −0.043 |
| lognormal_rho 0.92-S | −0.048 | 0.882 | 0.945 | −0.46 | −0.108 |
| LONG-092 (3 kernels, 5 500 rows) | — | — | — | −0.73 to −0.82 | −0.30 to −0.34 |

Reading: coverage_80 over-covers (interval would sit ≈ [+0.06, +0.10] above nominal at DEV size ⇒ FAIL [INF]); online E[S] ≈ 5 % low at every load while the oracle ratio is ≈ +1 %, i.e. the **length hazard** under-predicts N (consistent with C4), and that 5 % becomes −11 % to −34 % in mean T at 0.92. Every pilot label is INCONCLUSIVE by construction (one run per load), so the pilot cannot estimate P(G5 = PASS).

Logic loop [READ]: M3 at FINAL needs FROZEN_WP5 (DR-2 R4.1 `:135-137`; `queue_models.py:642-665`) ⇒ needs G5 = PASS (WP5 `:104`, `:123-126`; `wp5_gates.py:497-498`) ⇒ otherwise Table 3 "not evaluated", H2 not tested (DR-1 `:82`; sample-size §6A.5 `:291`), RQ3 empty (DR-2 `:220-221`), Scenario C (DR-1 `:143-145`).

P(G5 = PASS): not computed anywhere (`s11-planning-full.json` has FINAL cells only). Rough reading from the existing planning world [INF]: at 3 × 2 000 the p95 half-width ≈ 0.18 against a 0.15 tolerance even for a nearly correct M3 ⇒ P(G5 = PASS) very probably below the 0.8 stop line of pre-DEV `:48`. **To be confirmed by S11, not by this estimate.**

Code defects found (Category A unless stated): D1 pre-DEV §1 not implemented; D2 nothing produces the v4 G5 report (`pipeline_v4.py` missing, only caller is the verifier `evaluate.py:6205`); D3 circularity: Q1-state runs only with a FROZEN_WP5 contract (`evaluate.py:4424-4428`), but FROZEN_WP5 requires G5 first — Category A if a G5-only candidate contract is read into WP5 `:104`, else a one-line Category B clarification (reviewer); D4 P(G5) missing from Plan D Task 16; D5 one failed request in a 2 000-attempt run makes G5 unpassable (rule for that is Category B).

### Separation proposal (Category B) and the clauses it touches

Technical & Support Validity (G1, G2, G3, G4, G6, G7 + an eligible kernel from `select_service_family_v4`) decides freezing and FINAL scoring of M3-online / M3-oracle, H2 and RQ3; G5 is computed exactly as signed on SELECTION and reported as a diagnostic; an "M3 adequate in region R" claim needs G5 PASS **and** FINAL PASS in R. No tolerance, estimator, split, seed or family changes.

| Clause | Change |
|---|---|
| WP5 header `:9-12`, F1 `:74`, §3 intro `:94-96` | "every gate" ⇒ every TSV gate |
| WP5 G5 row `:104` | criterion kept; "→ not frozen" lapses |
| WP5 §4 `:123`, `:125`, `:126` | freeze on TSV; "stays UNSUPPORTED" and the extra OPEN-DEV collection lapse; Model B record stays |
| DR-1 H2 `:82`; Scenario C `:143-145`; §9 `:181` | "qualified" = TSV; Scenario B becomes reachable; §9 amended (role of G5, thresholds unchanged) |
| DR-2 R4.1 `:135-137`; `:18`; §11 `:264` | gates G1–G4, G6, G7; G5 diagnostic |
| DR-5 `:20`, §8 `:143-147` | procedure unchanged; note on G5's role |
| Sample-size §6A.5 `:291` (stays, now = TSV failure), `:292`, §6A.1 `:182` (lapse), §6D.2 c `:595-604` (lapses), §6D.12 item 4 `:843-848` (lapses), §10 `:939` (closed) | |
| Pre-DEV §1 `:29-36` (stays as diagnostic definition), `:48` (stop rule lapses), §4 `:97`, `:101-107` (extra seeds lapse; 127/131/137 stay reserved) | |

Extra-seed branch: not needed under the separation (saves ≈ 6.3 GPU h, cap 8.2 h, ≈ 14–18 USD, plus up to 2 h pod wait). Under the current rules it will most likely run, and the pooled second look is likely INCONCLUSIVE again at 0.92 [INF].

Counter-arguments (for the reviewer): FINAL is meant to confirm a DEV-adequate model; H2 inside a misspecified M3 (mean T bias ≈ −0.3 at 0.92) can move for the wrong reason; the proposal comes after a pilot probe (forking-paths risk); Scenario C is already an honest signed outcome; readers may take FINAL M3 rows as validated. Middle options (also B): (a) keep G5 gating for 0.40/0.75 only and score 0.85/0.92 for H2/RQ3 regardless; (b) keep G5 for M3's Table 3 adequacy verdicts but compute H2 and RQ3 whenever TSV passes (H2 as a within-model contrast, as the H3 amendment `:125` describes).

**Cross-link:** C3's main failure source at 0.92 (online E[S] ≈ 5 % low ⇒ large E[W] miss) is the C4 hazard bias. Any C4 decision changes the expected G5 picture; it must not be chosen for that reason.

## 4. C1 — remedies

- **Category A:** A1 `dev_row_sets` matches stages by model (7B CL-MIX1/OPEN-DEV; 3B CL-MIX1-3B/OPEN-DEV-3B, or a shared `base_stage` helper as in `diagnostics_v4.py:63-64`) and refuses empty or short subsets; A2 `select_service_family_v4` raises on empty `train`/`train_rho` before the candidate loop; A3 integration test on a DEV-3B fixture; A4 `model_rows_v4` emits `rho_target`; A5 a `_rho` winner's 3B refit uses OPEN-DEV-3B TRAIN only for the kernel and records `rho_fit_rows`; A6 when the `_rho` refit has < 2 distinct loads, record `gamma_rho_identified: false`, γ̂ and loads in the 3B receipt and a Table 4 footnote. Proposed tests: `test_dev_row_sets_3b_stage_names`, `test_dev_row_sets_refuses_empty_subset`, `test_select_v4_empty_train_raises`, `test_fit_3b_v4_on_v4_dev3b_fixture`, `test_model_rows_v4_rho_target_3b`, `test_3b_rho_winner_refit_uses_open_dev_3b_only`, `test_3b_rho_refit_rejects_missing_rho_target`, `test_3b_rho_single_load_flagged`.
- **2c, Category B:** Option A (§1 B1) makes γ_3B identified and E5 evaluated at trained loads; Option B carries γ_ρ from 7B — breaks R4.6 "kernel coefficients … re-estimated on 3B" (`dr2:165-169`), makes CALIBRATED a hybrid, 0 GPU; doing nothing leaves CALIBRATED load-flat (must then be flagged and chosen explicitly).
- **Interval form (Category B, pre-DEV note):** fix per-seed or load-stratified and add a per-load check or table; may shrink the candidate set; must not be tuned on Pilot 2. Category A regardless: report `ratio_by_run` grouped by `rho_target` in the freeze record.
- **Open (new):** `train_rho` row set must be pinned (C1 and C3 got different eligibility for lognormal_rho_q from different row sets).

## 5. C2 — options (both Category B)

- **Option A, keep `*_q`:** amend WP5 F4 `:77`, F12/G3 `:85`/`:102` (a clamp/plateau rule reverses "no clamping"), DR-2 R4.2/R4.3 `:139-144`; report a δ = 0 twin beside every `*_q` number and compute RQ3 on the twin. Candidate set 12.
- **Option B, `*_q` non-generative:** DR-2 R4.3 `:144` drops `+ δ ln(1+Q_adm)`; DR-2 §9 `:251` "ln ρ_nom only"; WP5 F4 permanently null, `q_adm` leaves `state_subset` (`wp5_contract.py:63-71`); Q_adm kept as a SELECTION residual diagnostic (consistent with P1-A01 `:33` "ablation candidate"). Candidate set 12 → 6. 0 GPU.
- The case for B rests on support and identifiability (q > 0 only at ρ ≥ 0.75; simulated q up to ~30 vs support ~6; Q_adm a proxy for future batch occupancy, like the forbidden `future_q`), not on the Pilot 2 δ or p99 shifts; the record must not cite those as its reason.
- **Category A under either option:** compute `max_supported_q_adm` in `g3_support` and carry `q_adm` in `coverage_rows`; refuse a manifest with `uses_q_adm` and a null q bound; `model_rows.py:83` must refuse or count a missing `q_adm` instead of setting 0; add the q check to the G3 dry run.
- **Open (new, not analysed):** F3 `max_supported_c_adm` on Pilot 2 TRAIN is 0–1 (short closed-loop runs). DEV will have 2 × 1 000 per K cell, but levels without a K cell (3, 5–7, 9–15) come only from open-loop rows; check the projected per-level counts against n_min = 100 before DEV.

## 6. C4, C5.3–4, C6 — remedies

- **C4 (Category B):** keep the registered hazard (DR-3 R3.5, `dr3:63`); add M3-empPMF as a diagnostic (same kernel, CRN), report e_spec = |e(M3-online)| − |e(M3-empPMF)| and e_cond = |e(M3-empPMF)| − |e(M3-oracle)|; amend DR-2 §1 `:39-49`, §7 `:215-221`, DR-1 RQ3 `:56`. H2 unchanged. 0 GPU. Pilot-motivated: admissible only as a diagnostic that changes no test or threshold. Not checked: effect on p99 (first moments only).
- **C5.3:** (a) reporting note that the H1b interval is conditional on the fixed TRAIN prefix (documentation); (b) cluster bootstrap as sensitivity only (Category B, DR-1 `:81`), optional.
- **C5.4:** documentation (inference conditional on a fixed pool); a reshuffle would be Category B (R3.4, `run_inventory_sha256`, new release).
- **C6 (Category A, wiring signed rules — sample-size §5 S7, §6D.9; DR-4 §4 M8, DR-3 R3.11):** new task in Plan D between Tasks 10 and 11, merged before Task 16: `predict_s7_v4`, `s7_block_v4`, `m8_final_v4` in `analysis/main/pipeline_v4.py`; `evaluate_final_v4` adds `s7` and `m8_final`; add the five modules of C6.3 to `REQUIRED_ANALYSIS_SOURCE_FILES`. Integration test `tests/analysis/test_pipeline_v4_s7_m8.py::test_evaluate_final_v4_wires_s7_and_m8_end_to_end` (S7 status COMPUTED for E3:0.85/0.92; S7 primary verdicts equal Table 3; labels ROBUST/CAPACITY_SENSITIVE with ≥ 1 sensitive fixture cell; Table 3 byte-identical with/without S7; M8 REPORTED per load; `analysis_code_hash()` changes when s7/m8 bytes change). Caveat: sample-size §8 calls FINAL M8 "open" — the researcher should confirm R3.11 covers it.

## 7. Staged execution plan

| Step | What | Category | Clauses | GPU delta | Pass criterion |
|---|---|---|---|---|---|
| 1 (before release cut) | Decide B1 (3B loads: expand / split / carry γ / keep + flag), B2 (CAP-QUAL replicates), B4 (3B c = 12: levels rule or K12 cell); B3 no change | B | DR-4 `:41-42`; sample-size §2; DR-2 R2.6, R2.7 replicates rule; pre-DEV §3; A′ digest | 0 to ≈ +3.2 h / +7 USD | Signed record; new configs pass `nvidia_contract` validation and the cost model stays inside every cap |
| 2 (before DEV, records only) | Decide C3 (separation / middle option / keep), C2 (Option A/B), interval form for mean preservation, C4 diagnostic, C5.3 note, C6 M8 scope | B | §3, §4, §5, §6 above | C3 separation saves ≈ 6.3 h of extra seeds | One decision record per item, signed by the researcher, reviewer comments appended |
| 3 | Category A fixes: pre-DEV §1 in code (D1), G5 producer (D2), D3 per the step-2 ruling, C1 A1–A6, C2 A-fixes (q bound, null-bound refusal, missing q_adm), C6 wiring + hash list, Plan D Task 16 gains P(G5) | A | already-signed rules | 0 | Named tests red → green; ruff clean; reproducer tests unchanged; no expected value changed |
| 4 | S11 in the planning world, including P(G5 = PASS) per load and overall (if G5 gating is kept) | A | pre-DEV `:48` | 0 | Reported; if < 0.8 under the kept rule, stop and report |
| 5 | Rehearsal blockers D1–D3 (FINAL qualification path, closing stage tool), interim re-sync, local three-campaign rehearsal through FINAL | A (+ B for D1/D2) | config-digest note A′ §6.1, decision (e) | 0 | Rehearsal passes through FINAL freeze, collect, S6 and export |
| 6 | Freeze `analysis_code_hash()` (Plan D Task 16), release cut, image, T9 | — | — | per signed run table | Only after steps 1–5 are signed and green, and an explicit yes for the billable parts |

## 8. Not verified

- True seed-to-seed variance within a load (block proxy used); 3B behaviour beyond one pilot run at 0.75; no 3B K16 collect run in Pilot 2.
- No DEV λ̂_cap yet; all 3B minutes scale with 1/λ̂_cap(DEV).
- The C2 probe called `simulate_state`, not the `simulate_scenario_state` wrapper; arrivals synthetic Poisson; marks resampled from TRAIN.
- C3 probe used 50 (and 10) MC reps; coverage and per-level values for the gamma kernels only at 0.40; no CRPS ranking.
- C4 first moments only, no p99.
- `evaluate.py:4077-4084` handling of the 3B stage names; F3 c support projected to DEV.
- Pilot 2 is PILOT_ONLY throughout; none of these numbers is a gate outcome.
