# Post-signature batch plan: records 1 and 2, H3 amendment, re-rehearsal, gate (Paper 1, 2026-12-07)

**Status:** DRAFT for the reviewer (one approval). Tasks marked NOW run already under ruling point 2; every other task waits for this plan's approval (ruling point 3). Release cut, image build and T9 are out of scope (ruling point 6).

**Goal:** Implement what the signed records of 2026-12-07 release for code, in this order (ruling point 5): (i) what blocks the image; (ii) the analysis that must be done before `analysis_code_hash` is frozen; (iii) the Mac three-campaign re-rehearsal through FINAL, S6 and export; (iv) the full gate run by the main session, then the controller's one release re-sync.

**Spec (signed, read only).** The signed records live on branch `feature/paper1-v4-run-limits` (`25a7186`), path R = `.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing/docs/decisions/`. They are **not** on this code branch; cite them by R path.
- Record 1 `2026-12-07-paper1-pre-release-campaign-amendment.md` (§1–§12), SIGNED.
- Record 2 `2026-12-07-paper1-pre-dev-analysis-amendment.md` (§1–§9), SIGNED.
- H3 amendment `2026-12-07-paper1-dr1-h3-amendment.md` (status line: SIGNED 2026-12-07, §10).
- Sample-size record `2026-12-04-paper1-main-sample-size-draft.md` (SIGNED rev. 4: §6A.6 caps, §6C, §6D.8–§6D.12, appended note 2026-12-05).
- Pre-DEV note `2026-12-05-paper1-pre-dev-note.md` (SIGNED; §3 S6 pairing, §4 seeds).
- Run limits `2026-11-25-paper1-v4-run-limits-and-continue-rule.md` (SIGNED; L5, L6, L8).
- Existing plans reused, not restated: Plan A1 `2026-12-05-paper1-main-a1-contract-final-path-plan.md`, Plan C `2026-12-05-paper1-main-c-analysis-gate-s7-prefinal-plan.md`, Plan D `2026-12-05-paper1-main-d-s10-s11-plan.md`, rehearsal sheet `2026-12-07-paper1-three-campaign-rehearsal-sheet-plan.md`; rehearsal findings D1–D3 in `docs/evidence/three-campaign-rehearsal-2026-12-07/README.md:97-115` (the brief's pointer to the red-team audit README is to its defects D1–D5, `:94`, which are different).

Line numbers below were read on 2026-12-07 at `80db754` (this branch). Another agent is editing configs, contract and tests now; re-anchor every line by its symbol before editing.

## Global constraints

1. No GPU run, pod, image build, weight or dataset download, or any billable action. Every download needs a yes in chat.
2. No push to `main`, no merge, no change to Draft PR #2. Work on `feature/paper1-main-campaign-code`.
3. Frozen releases (`outputs/releases/2026-11-11-transfer-bundle-v13/`, `…-v12/`), campaign-v2 configs, historical bundles, evidence bundles and raw data are never modified.
4. `src/paper1/` and `analysis/main/` change only for the clauses each task names.
5. Anything that changes an estimator, split, threshold, seed role or source digest beyond a signed clause is Category B: write a record and stop.
6. No expected value is changed to make a test pass; every changed expected value cites its signed clause. Known baseline failures are `xfail(strict=True)`.
7. TRAIN / SELECTION / FINAL isolation. No FINAL data is read; FINAL values are never printed (also by tooling, ruling requirement (a)).
8. Mac/T3 evidence is engineering evidence only.
9. t12 rule (reviewer ruling 2026-12-07 option (a)): no `skipif`/`skip` to make a test pass on root or on the Mac; tests are made root-safe instead.
10. Release guards (descriptor, `release.json`, audit pins) are stale until the controller re-syncs once in (iv). Tests that fail only on that staleness are named, not "fixed".
11. Greps exclude `release-assets-v2` and `*.jsonl`. Prompt text is never printed.
12. Max 3 review rounds per task (AGENTS.md).

## Task table

| ID | Title | Signed clause | Cat. | Blocks image | Status |
|---|---|---|---|---|---|
| **(i) blocks the image** | | | | | |
| N1 | Configs dev / dev-3b / main for the new cells | R1 §1, §2, §4, §5a, §7, §10 b1 | A | yes | NOW (`80db754`) |
| N2 | Contract constants and run-table validation | R1 §7, §10 b2 | A | yes | NOW |
| N4 | `tests/in_image_suite.txt` + no-git test | reviewer requirement 2026-12-07 | A | yes (T9 reads it) | NOW |
| I1 | FINAL qualifies on itself (§9) | R1 §9.1–9.7, §10 b5 | A | yes | AFTER-APPROVAL |
| I2 | S6 / FINAL-start pairing on replicate means | R1 §2 (replaces pre-DEV §3), §10 b3 | A | yes | AFTER-APPROVAL (not in the ruling's lists; see Q2) |
| I3 | SELECTION replacement seeds 127, 131, 137 | R1 §6.1 (a), §10 b6 | A (+ Q3) | yes | AFTER-APPROVAL |
| I4 | Top-up campaign, seed 113 | sample-size 6D.11 item 4; pre-DEV §4; R1 §6.1 (b) | A | yes | AFTER-APPROVAL (missing on the branch; see Q4) |
| I5 | Tools for the hand-copied operator steps | reviewer requirement (a), 2026-12-07 | A | yes (operator tooling ships in the release) | AFTER-APPROVAL |
| I6 | Workload asset rebuild | ruling 4b; R1 §1, §4, §5, §6.1, §9.2 | A | yes | AFTER-APPROVAL |
| **(ii) before the analysis code hash is frozen** | | | | | |
| N3 | Per-model ln ρ_nom clamp + pin | R1 §5b, §10 b3 | A | no | STOPPED: mechanism needs a ruling (Q13) |
| N5 | Pilot-2 W/S/T recount, one evidence line | ruling point 2 | A | no | NOW |
| A1 | H3 code (Plan D Tasks 1, 4, 12, 13) | H3 §2, §3, §5, §9 | A | no | AFTER-APPROVAL |
| A2 | `FAMILIES_V4` = six names; `state_subset` | R2 §2.2, §2.3, §7 b2 | A | no | AFTER-APPROVAL |
| A3 | Q_adm residual diagnostic | R2 §2.4 | A | no | AFTER-APPROVAL (not in the ruling's lists; see Q2) |
| A4 | `wp5_decision`, G5 report producer, D3 | R2 §1, §7 b1 | A | no | AFTER-APPROVAL |
| A5 | M3-empPMF, e_spec / e_cond, secondary comparison | R2 §4, §7 b3 | A | no | AFTER-APPROVAL |
| A6 | H1b prompt-cluster sensitivity | R2 §5.2, §7 b4 | A | no | AFTER-APPROVAL |
| A7 | μ̂ pooling pin | R1 §5e, §12 item 2 | A | no | AFTER-APPROVAL |
| A8 | S11 world: new cells and two probabilities | R1 §8 last bullet; R2 §1.6 (ruling D) | A | no | AFTER-APPROVAL |
| A9 | Plan C / Plan D text edits; WP5 re-sign template | R2 §7 b5, b6; R1 §5b | A (docs) | no | AFTER-APPROVAL |
| **(iii) Mac re-rehearsal** | | | | | |
| R1 | Fake hardware that varies per campaign | reviewer requirement (b) | A (test fixture) | no | AFTER-APPROVAL |
| R2 | Three-campaign rehearsal through FINAL, S6, export | A′ condition 7; R1 §9 | — | no | AFTER-APPROVAL |
| **(iv) gate and documents before the rental** | | | | | |
| G1 | Full gate by the main session, then one re-sync | reviewer requirement 2026-12-07 | — | gate | AFTER-APPROVAL |
| P1 | Pre-authorization draft for the main rental | ruling 4c | B (record) | no (before any pod) | AFTER-APPROVAL |
| PB2 | Per-chunk timing | sample-size 6D.8, 6D.11 item 11, 6D.12 item 7 | — | — | **DROP** (below) |

Counts: (i) 9 tasks (3 NOW), (ii) 11 (2 NOW), (iii) 2, (iv) 2, plus PB2.

## (i) Tasks that block the image

**N1, N2, N4 (NOW; listed, not re-planned).** N1 is committed (`80db754`: `replicates = 2`, RHO020 7B, OPEN-DEV-3B RHO020/040/085, K12-3B, headers 44 / 74 550, 20 / 27 000, 122 / 350 878). N2: `src/paper1/nvidia_contract.py:1054-1055` (`V4_MAIN_RUNS` 122, `V4_MAIN_COMPLETIONS` 350 878), the 3B levels at `:1144-1146` (K12 already in), the OPEN-DEV / OPEN-DEV-3B loads after `:1155`, the main count check (record cites `:1318`). N4: `tests/in_image_suite.txt` with the `-k` filters, a Mac test that refuses `git` use in listed files; the future T9 sheet reads the list. Done when the named tests and `tests/test_nvidia_release_v4_campaigns.py` pass except the stale-descriptor set (constraint 10).

**I1. FINAL qualifies on itself (R1 §9).**
- Files: `src/paper1/nvidia_workload.py` `_build_assets_v4` (`:3803`; a labelled capacity-measurement set inside FINAL's assets, built from the DEV opening's workload for the same model, seeds 1101/1102); `src/paper1/nvidia_commands.py:2318-2324` (qualify's prompt selection accepts only that label in a FINAL campaign; still refuses FINAL prompts); the FINAL-start / DEV-opening ratio per model with the 5 % stop before that model's FINAL block (`src/paper1/nvidia_capacity_qualification.py`, beside `build_closing_check_report` `:703`; threshold R4.12); candidate-main's v4 phase map (`environment/nvidia/prepare-operator-inputs.py:581-626`) accepts FINAL's own report only; **remove the legacy reuse path** `init-campaign --reuse-calibration-from` (`prepare-operator-inputs.py:1237-1310`, argument `:1955`) for v4 (v2 behaviour per `OPERATOR_HANDOFF.md:88` stays unless the reviewer says otherwise, Q5); FINAL scenario freeze keeps the DEV values (C8 unchanged; test only).
- Operator order (R1 §9.5) goes into the main-rental operator guide: 7B restart → qualify → E3, E6; 3B restart → qualify → E5.
- Tests: `test_final_qualify_never_selects_a_final_prompt` (a FINAL bundle with the capacity label removed refuses as today); `test_capacity_prompt_never_enters_a_final_run` (expand every FINAL run's attempts; no prompt id of the capacity set); `test_final_capacity_workload_equals_dev_opening` (same prompt ids, order, seeds per model); `test_final_start_ratio_stop` (ratio 1.051 → stop before the block, 1.049 → continue, reported beside S6); `test_final_scenario_freeze_uses_dev_rates`; `test_legacy_reuse_refused_for_v4`.
- Depends on N1, N2. Feeds I6.

**I2. Pairing on replicate means (R1 §2).** With `replicates = 2` at the DEV opening, the S6 and FINAL-start ratios use replicate means, with per-seed ratios 1101/1101 and 1102/1102 beside them. Files: `src/paper1/nvidia_capacity_qualification.py:93-96` (`CLOSING_PAIRED_SEED`, comment "replicates = 1 … seed 1101 only"), `:703-773` (`build_closing_check_report`, headline at `:717-718`); `analysis/preregistered/s7_capacity_sensitivity.py` (S7 reads the ratio). Tests: closing report with openings (a, b) and closings (c, d) gives headline mean(c, d)/mean(a, b) and both per-seed ratios; S7 uses the headline. Expected values that change cite R1 §2.

**I3. Replacement seeds 127, 131, 137 (R1 §6.1 a).** A lost OPEN-DEV SELECTION run (PARTIAL `CLIENT_TIMEOUT_CONFIRMED_STOP`) is replaced by one run in the same cell and size, seeds in the order 127 → 131 → 137, during DEV before the pre-FINAL gate; at most one per lost run; a lost replacement is accepted and reported. Design proposal (as A1 Task 9 does for top-ups): one campaign `nvidia-campaign-v4-dev-replacement` (SELECTION, seeds 127/131/137, cells RHO040/075/092 × 2 000) whose run is named by a selection file; a run-limits tool that names the next seed from the ledger (refuses a second replacement for the same lost run, refuses before DEV is complete, refuses after the pre-FINAL gate). Files: contract, a new config, `src/paper1/nvidia_release.py:469-475` (`V4_RELEASE_CAMPAIGNS`), the operator guide. Tests: seed order; one per lost run; refusal for a run lost before measurement (L5 rerun applies instead); FINAL never replaced (R1 §6.1 c). **The analysis role of a replacement run is not stated (Q3).**

**I4. Top-up campaign, seed 113.** `grep` finds no `V4_TOPUP`, `dev-topup` or seed 113 in `src/` or `configs/`; Plan A1 Tasks 9–10 (`:399-466`) were not executed. Implement them as written, with the cell table extended to the cells record 1 adds if the reviewer says top-ups cover them (Q4). Tests: A1 Task 9–10 tests.

**I5. Tools for the hand-copied steps (requirement a).** The rehearsal driver copies three things by hand (`tests/t3_fake_vllm/rehearsal_three_campaigns.py:330-345` calibration files, `:359-372` the two DEV `scenario-freeze.json` + runtime-config keys, `:378-379` `e3-final-sizes.json`). Add `prepare-operator-inputs.py` subcommands (`copy-calibration`, `name-dev-scenario-freezes`, `install-e3-sizes`) that copy by digest, verify, write a receipt, refuse overwrite, and print only paths and SHA-256 values (never FINAL values). Tests: byte-equal copy, refusal on digest mismatch and on existing target, output contains no number from the copied JSON bodies.

**I6. Workload asset rebuild (ruling 4b).**
- How assets are built today (read): `paper1ctl build-assets-v3 --config <v4 config> --slice-dir <slice> --snapshots main7b=<dir> external3b=<dir> --out <tree> [--dropped-from <R3 recount manifest>]` (`src/paper1/nvidia_commands.py:281-287`, `:8530-8600`) → `nvidia_workload.build_assets` → `_build_assets_v4` (`:3803`), which expands every run of the config and writes the prompt bank and inventories; `attempt_counts` cover `V4_RELEASE_CAMPAIGNS` (`nvidia_release.py:2421-2448`). It runs in `.venv-workload` (transformers; pilot checklist `:55`).
- New runs to cover: 7B OPEN-DEV RHO020 (seeds 11, 29); 3B OPEN-DEV-3B RHO020/040/085 (11, 29); CL-MIX1-3B K12 (11, 29); FINAL's labelled capacity-measurement set (I1); replacement seeds 127/131/137 (I3); top-up 113 (I4).
- Download: **none expected for data** — the slice is fixed, a cell's prompts cycle in stored order when attempts exceed the cell (`_KNOWN_LIMITATIONS_V4`, `nvidia_workload.py:3409-3412`), and the new runs re-serve existing TRAIN / SELECTION cells (pre-DEV §4). The tokenizer snapshots must already be local; if they are not, fetching them is a download that needs a yes in chat. The R3 dropped set is per prompt and is reused through `--dropped-from` (tokenizer gate record, Option B); whether R3 must be re-run is Q6.
- Tests: the rebuilt manifest is schema 2.2.0 with the new run ids; no FINAL prompt id in any DEV / replacement / top-up run; the capacity set's ids are disjoint from FINAL prompts; `attempt_counts` match the configs.
- Depends on I1, I3, I4, N1, N2. Blocks the re-sync in G1.

## (ii) Analysis before `analysis_code_hash` is frozen

**N3 (NOW).** `analysis/main/service_model.py:132` (`RHO_NOM_CLAMP`), uses at `:148-156` and `:2324`; pin `tests/analysis/test_v4_feature_sets.py:97`. Per model: 7B [0.20, 0.92], 3B [0.20, 0.85]. **N5 (NOW).** Pilot-2 W/S/T recount as one evidence line; not re-planned here.

**A1. H3 code (H3 amendment §9; ruling 4a).**
- Plan D Task 1 (`model_rows_v4`, Plan D `:106-171`): replace `admit_s`/`finish_s` from the client clock (`arrival_s + W`, `arrival_s + T`, Plan D `:122`) with per-request `native_scheduled_ns`, `native_output_envelope_ns` and `decision_id` of the FIRST_SCHEDULED / COMPLETED events of the run's admission trace (H3 §2.3, §8.2). Test: a trace fixture gives the engine times, not the client times; READMITTED never sets `t_adm`.
- New `expected_log_s` helper next to `distribution_moments` (`service_model.py:1280`) with the closed forms of H3 §2.2; test against Monte Carlo per family (documentation; R unchanged).
- `analysis/main/evaluation_v4.py:291` `h3_admission_independence`: per-run (r_i, ΔA_i) grouped by seed and load; A_i^pred over (t_adm,i, t_adm,i + Ŝ_i], joint admissions (same `decision_id`) excluded; interior filter with excluded count per run; centring λ_r Ŝ_i with λ_r = ρ_nom × λ̂_cap,main7b; R_{s,l}, R̄_s, t interval (df 2, 4.302653); seed set {47, 61, 79} and three loads checked; verdict + sign of the mean; winning kernel's σ; NOT_EVALUATED / NO_QUALIFIED_KERNEL.
- Plan D Task 4 (`fit_dev_v4`, `DevFit.h3`, Plan D `:265-331`): calls the above; tests in `tests/analysis/test_pipeline_v4_fit_dev.py`: hand cases for joint admissions, the interior filter, centring; NO_QUALIFIED_KERNEL.
- Plan D Task 12: the H3 §5 diagnostics (per-load R and t intervals with 0.92 marked null-biased; pooled Spearman per seed; slopes b_{s,l} and 100·(e^b − 1) %; uncentred Spearman; Spearman(r_i, Ŝ_i); realised-window Spearman with a fixed-seed permutation reference ≥ 200; optional admission-state strata). Task 13: World/WorldRun admission events carry `decision_id`.
- Changed test: `tests/analysis/test_v4_evaluation.py:232` `test_h3_by_hand_three_seeds_two_degrees_of_freedom` (expected values cite H3 §3); `:213` unchanged. Rows of seeds 127/131/137 never enter (H3 §2.8) — but see Q3.

**A2. Six kernels (R2 §2.2–2.3).** `FAMILIES_V4` (created by Plan D Task 1, Plan D `:125`) holds lognormal, gamma, weibull and their `_rho` forms. `analysis/preregistered/wp5_contract.py:31`, `:69-79`: `state_subset` must be `["c_adm"]`; a `q_adm` subset is refused. `_COMPLEXITY_RANK` `_q` entries (`service_model.py:118-128`) stay for v3 golden outputs. Tests: Plan D Task 2 tests read "6" (`:191-197`); WP5 contract refuses `["c_adm", "q_adm"]`; the C.3 refusals stay (R2 §2.5).

**A3. Q_adm residual diagnostic (R2 §2.4).** Mean residual of ln S under the frozen kernel per Q_adm level with n ≥ 100 on SELECTION, and a descriptive slope; gates nothing. Belongs to Plan D Task 12. Test: hand rows.

**A4. `wp5_decision`, G5 producer, D3 (R2 §1).**
- `analysis/preregistered/wp5_gates.py:540-569`: the decision uses G1–G4, G6, G7 and an eligible kernel (step 1 or Duan step 2 of `select_service_family_v4`); G5 is carried as a diagnostic field; `UNSUPPORTED_G5_FAIL` and `NOT_FROZEN_G5_INCONCLUSIVE` lapse as decisions; the Model B record text stays on G5 = FAIL; `_ACTIONS` (`:455-483`) drop the extra-seed collection and the 2 h wait (R2 §1.6). Plan C's table (`:636-643`) is edited in A9.
- G5 producer (audit D2): from `DevFit` (A1) write the v4 SELECTION adequacy report that `g5_from_selection_report` (`:492`) and `verify_selection_adequacy_report` read.
- D3 (audit `:94`): `evaluate.py:4498`, `:5916` run Q1-state only with `FROZEN_WP5`; G5 needs Q1-state first. Implement as the audit's Category A branch: a G5 **candidate** contract (status not FROZEN) read under R2 §1, used only for the SELECTION report. If the reviewer reads this as more than R2 §1 allows, it is Q7.
- Tests: decision table rows (G5 FAIL with TSV pass → eligible, G5 label present; no eligible kernel → no M3); producer round trip; candidate contract refused outside SELECTION.

**A5. M3-empPMF and the decomposition (R2 §4).** Plan D Tasks 9, 10, 12: the variant (same kernel and random numbers as M3-online, N from TRAIN empirical capped PMF per L_bin); e_spec,r, e_cond,r per FINAL run at 0.85, 0.92; exact identity e_spec + e_cond = Δ_r; secondary comparison e_cond > 0 with the DR-5 §3 interval; captions and Table 3 G5 label (R2 §1.4). Tests: identity to 1e-12 on a synthetic world; empPMF fitted on TRAIN rows only (FINAL spy).

**A6. H1b cluster sensitivity (R2 §5.2).** `analysis/preregistered/h1b_scv1.py` (`scv1_interval` `:55`): a prompt-id cluster bootstrap beside the request bootstrap; descriptive. Test: clusters resampled whole.

**A7. μ̂ pooling (R1 §5e).** `diagnostics_v4.py:51` pools by stage, so all OPEN-DEV TRAIN loads enter; add a pin test with a RHO020 run included.

**A8. S11 world (R1 §8; R2 §1.6; Plan D Tasks 13, 15, 16).** WP's cell list gains the new TRAIN cells; Task 16 reports P(at least one eligible kernel) and P(all TSV gates, c support to 16), stop line 0.8; the P(G5) stop lapses. The signed planning world is in an evidence bundle (`docs/evidence/sample-size-planning-2026-12-04/scripts/s11_planning.py`) that is never overwritten: the new planning output goes into a new bundle (Q8).

**A9. Text edits.** Plan C `:629-649` table and texts (R2 §1); Plan D `:45`, `:86-87`, `:125` (12 → 6 kernels), `:48`, `:549`, `:591`, `:675` ("clamped" at 0.20 removed for 7B; R1 §5b cites old lines `:521`, `:563`, `:642`), Task 10 H2 rule (R2 §4), Task 16 (A8). WP5 re-sign template with G5 as a diagnostic (R2 §7 b6), under `docs/decisions/` when the re-sign is due (no file now).

**Not in this batch:** M8 on FINAL is wired (`d09128b`); B1 floors (`f05ea3f`, `901baed`) and G3 support (`14b6f34`) are done; manuscript notes (R1 §5e, R2 §5.3) wait for the manuscript.

## (iii) Mac re-rehearsal through FINAL, S6 and export

**R1. Fake hardware per campaign (requirement b).** `tests/t3_fake_vllm/preflight_seam.py:39-40` (`LOCAL_FAKE_HARDWARE`) and `mac_probes.py:26` (`temperature_c`), `:58` (`free_disk_gb`), plus the log tail: values derived from the campaign id and capture count, so `runtime_sha256` differs between DEV, DEV-3B and FINAL while the A′ stable fields stay equal. Test: two captures of different campaigns give different `runtime_sha256` and pass A′; a change in a stable field refuses.

**R2. Rehearsal.** Update the sheet and driver: hand copies replaced by I5 tools; FINAL runs qualify on itself (I1) → freeze → sealed tiny collect (E3, E6, E5) → `stop-owned` → S6 `stage --scope closing` → `closing-check` → export → `verify-copy`; the FINAL-start ratio printed. **Report every refusal, including ones considered normal**, one row each in `outcomes.jsonl` and the README. New evidence bundle `docs/evidence/three-campaign-rehearsal-<date>/` (the 2026-12-07 bundle is not touched). Depends on (i) and on prepared assets for the code under test (Q9). Pass = FINAL freeze, sealed collect, S6 and export reached with no unexpected refusal.

## (iv) Gate and documents before the rental

**G1. Full gate (main session, not a subagent).** Whole suite on Python 3.12 (`PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=…`), golden and rehearsal tests included; v2/v3 golden and rehearsal scientific outputs byte-identical (R1 §12 item 6; §6.2 reading); guards; `ruff`; `git diff --check`; report passed / failed / xfailed. Then the controller's one release re-sync and the stale-descriptor tests green. Plan D Task 16 (hash freeze, S11) is its own checkpoint after this and stops as Plan D says.

**P1. Pre-authorization draft (ruling 4c)** — a decision-record draft `docs/decisions/<date>-paper1-main-rental-pre-authorization.md`, written after (i)–(iii), to the reviewer, then the researcher's signature, before any pod. Contents and sources:
- Caps: stage caps of sample-size §6A.6 (setup 2.5 h, qualify 5.2, estimate 5.3, rehearsal 4.33, DEV collect 56.7, DEV export 2.0, top-ups 6.0, FINAL collect 89.6, export reserve 3.0; whole rental 174.6 h / ≈ 382 USD at 2.19 USD/h); expected 128.6 h / ≈ 282 USD (R1 §8); contingent replacement runs ≤ about 1 h each, at most three (R1 §6.1, §8).
- Continue / stop: `CAPACITY_REPLICATES_DISAGREE` (d > 0.05) at the DEV opening and at FINAL start, d > 0.03 → next size 3 200 (R1 §2); FINAL-start / DEV-opening ratio outside 1 ± 0.05 → stop before that model's FINAL block (R1 §9.4); unsealed receipt at the first qualify server stop → stop before DEV (6D.12 item 3); L5 (no rerun after measurement starts); R1 §6.1 replacements; host change under R4.12 with marking (6D.9).
- Balance: ≥ 79 USD at creation; alert at the first read below ≈ 60; floor action at the first read ≤ ≈ 33 (stop after the current run, export, copy); missed-read floor 26 + 2.19 × hours since the last read (§6C, 6D.9, 6D.12 item 2); auto-pay off (appended note 2026-12-05), so top-ups by hand at the §6C clock times, last one 53 USD (option A). **The §6C table assumed 120 h; at 128.6 h the draft must add one top-up (inferred: after the 84 h top-up the balance is ≈ 105.5 USD and crosses 60 USD near 105 h and 33 USD near 117 h).**
- Progress: every 3 h one line from the spool listing only (unit count, elapsed time, balance); during FINAL no vLLM log, drain evidence or bundle content is opened (6D.12 item 5).
- Lapsed items stated: G5 extra collection and the 2 h G5 wait (R2 §1.6).

## PB2: drop

**Decision: drop.** Sample-size 6D.8 ends "PB2 is the lowest-priority item. If it delays the image, it is dropped, and the record says so"; 6D.11 item 11 and 6D.12 item 7 keep it droppable. No PB2 code exists on the branch (only the plan `2026-12-05-paper1-main-a3-pb2-chunk-timing-plan.md`); doing it now needs tests a–e and an L1 arm with the flag ON at T9, on a critical path that record 1 has already lengthened (I1–I6). Where the drop is written is Q10.

## Open questions for the reviewer

1. **Records not on the code branch.** Records 1, 2, the H3 amendment and the pre-DEV note exist only on `feature/paper1-v4-run-limits`; the code branch's tests and docstrings cite them. Merge them into this branch before (iv)?
2. **Unlisted tasks.** I2 (S6/S7 pairing, R1 §2 and §10 b3) and A3 (Q_adm diagnostic, R2 §2.4) are signed but in neither ruling list. Placed as AFTER-APPROVAL Category A; confirm.
3. **Replacement runs in the analysis.** R1 §6.1 (a) puts a replacement "in the same cell". It does not say whether its rows replace the lost run in family selection (CRPS over 9 runs), the mean-preservation interval (nine ratios, R2 §3.1) and H3 (R̄_s needs all three loads of a seed). The pre-DEV note `:107` and H3 §2.8 exclude seeds 127/131/137 from selection and H3, but were written for the lapsed G5 extra collection. Either reading changes a seed's role in an estimator → may need a one-line Category B clarification before I3 and A1.
4. **Top-up campaign.** I4 is owed by the signed list (item 4, blocks the image) and has no code. Should its cell table include RHO020 7B, the 3B cells and K12-3B (A1 Task 9 lists 7B cells only)? A 3B top-up was never named.
5. **Legacy reuse path.** Remove it for v4 only, or entirely (v2 handoff `OPERATOR_HANDOFF.md:88`)?
6. **Tokenizer gate R3.** Is the existing recount manifest reused for the rebuilt tree (`--dropped-from`), or must R3 run again because runs and attempt counts changed?
7. **D3.** Is a non-frozen G5 candidate contract read under R2 §1 (Category A), or does it need the one-line clarification the audit named?
8. **S11 planning world.** New bundle for the updated WP cell list, accepted?
9. **Rehearsal release.** The 2026-12-07 rehearsal used an interim re-sync (`591bee8`) and assets for `ddb085db`. (iii) needs assets and a descriptor for the new code; is an interim re-sync allowed before the one re-sync of (iv)?
10. **PB2 drop note.** An appended note to the sample-size record (as on 2026-12-05) or a line in P1?
11. **Caps against L6 and L8.** Run limits L8.1 asks caps ≥ 1.5 × worst-case expected; L6 (`src/paper1/nvidia_feasibility.py:289`, `FEASIBILITY_MAX_SHARE = 0.70`) refuses `freeze` when the expected total exceeds 70 % of the cost approval. Sample-size §7 set caps at 1.3 ×; after R1 §8 DEV collect is 50.2 h against 56.7 h (1.13 ×). If each DEV campaign's cost approval is bounded by the DEV collect cap, L6 refuses (0.70 × 56.7 = 39.7 h < 50.2 h). P1 must say which authorization each campaign's `cost-approval.json` carries.
12. **FINAL qualify cap.** R1 §8 counts the 1.20 h FINAL qualification under "FINAL collect + FINAL qualification" (89.6 h), but it runs as a `qualify` stage. Which stage cap applies?

Added by the controller after the NOW tasks reported (2026-12-08):

13. **N3 clamp mechanism (N3 stopped, no code).** R1 §5b fixes the values (7B [0.20, 0.92], 3B [0.20, 0.85]) but no model identity reaches the clamp: `log_rho_nom(value)` takes no model, `ServiceModel` and its manifest payload carry none, and prediction inputs carry only `rho_target`. Option (A): store the model (or its clamp) on `ServiceModel` at fit time, which adds a key to the frozen service-model payload. Option (B): carry `model_id` in each row / `x`, with every prediction caller passing it, and refuse a `_rho` row without a known `model_id`. Either way `feature_policy["rho_nom_clamp"]` (compared exactly at freeze) becomes a per-model mapping. The pin `tests/analysis/test_v4_feature_sets.py:153-155` (0.20 and 0.40 predict the same) is reversed for 7B by §5b. Which option, and is a missing model refused?
14. **FINAL prediction without `rho_target`.** The legacy FINAL state kernel builds `x_a` with input_tokens, task_class and generation_mode only (`analysis/main/evaluate.py:2310-2314`; the oracle sampler at `:1160` likewise), so a `_rho` winner would raise in `log_rho_nom` at FINAL. Plan D `evaluate_final_v4` must pass the attempt's `rho_target` (and the model, per Q13). Proposed as Category A inside A1/Plan D Task 10 with a test that a `_rho` winner predicts at FINAL; confirm.
15. **Attempt pins.** N1 pinned attempts as 1.1 × target (record 1 §6.1 "Read"), since R1 §7 states runs and completions only. Confirm §6.1 covers these values.
16. **FIXED_LENGTH count.** The pilot-2 recount (N5, `187a286`) finds 1 540 E1 rows; R1 §6 quotes 1 760 FIXED_LENGTH attempts. Not reconciled (attempts vs rows); informational.

## Inconsistencies found in the records (reported, not fixed)

- R1 §6.2 sits after §10 (numbering order). R1 §5b cites Plan D `:521`, `:563`, `:642`; those texts are now at `:549`, `:591`, `:675`. R1 §5b cites `service_model.py:123-125` and uses at `:908`, `:1198`, `:1711`, `:2303`; today the constant is at `:132` (uses `:156`, `:2324`). R2 §7 cites `wp5_gates.py:478-503` and `:400-412`; today `:540-569` and `:455-483`. The audit cites `evaluate.py:4424-4428`; today `:4498`.
- H3 §10: the sign-off table header appears twice, with the reviewer note between them.
- H3 §2.2 and §9 still speak of "every one of the 12 DR-2 kernels" and ln(1+Q_adm); R2 §2.6 covers it by cross-reference.
- R1 §8 headroom (1.13 ×) is compared with the signed cap only, not with L6/L8 (Q11).
- §6C top-up table assumes 120 h; R1 §8 gives 128.6 h (P1).
- The brief places the H3 amendment under this branch's `docs/decisions/`; it is not there (Q1).

## Approval and progress (controller, 2026-12-08)

Approved by the reviewer on 2026-12-08 with answers Q1–Q16 (relayed in chat). Done since: Q1 records on this branch `f89faba`; N3 `f6aa345` (Q13 option A); I2 `e993275`; I1 partly `c219bea`, `2641385`; I4 `8a08c77`; I5 `744f305`. Category B note (Q3, Q4, Q16, PB2, P1 pointer) drafted on `feature/paper1-v4-run-limits` `606b3b6`, awaiting reviewer and signature; I3 waits for it. I6 waits for I3 so the asset tree is built once.

## Open questions, round 2 (for the reviewer)

17. **FINAL's own capacity measurement (R1 §9.1, §9.4).** Which command runs FINAL's two capacity replicates (k = 16, seeds 1101/1102)? Today `qualify` runs only the A/B/C overhead blocks and probes, and `estimate` refuses FINAL. Proposal: in a v4 FINAL campaign `qualify` also runs the DEV opening's closed-loop replicates, writes `qualification/final-start-capacity-<model>.json`, and `collect` refuses a model's FINAL block unless that model's FINAL-start report has `final_block_may_start = true` (the pure decision exists: `build_final_start_check_report`, `c219bea`).
18. **A/B/C overhead gates in FINAL qualify.** §9.3 uses FINAL's qualification for the A′ check and candidate-main, which need a QUALIFIED A/B/C report; §8 prices only the two replicates (1.20 h). Proposal: FINAL qualify runs A/B/C as well (prompts from the labelled capacity set, already routed in `2641385`), and P1's FINAL qualify cap line (Q12) includes the A/B/C time.
19. **Per-model order (§9.5).** "Each model qualified immediately before its block" needs a per-model `qualify` (today one call qualifies both models). Proposal: `qualify --model <id>` for v4 FINAL, collect refusing a model's block without that model's qualification after the last server restart; the order goes into the main-rental operator guide (none exists yet; plan task for the guide = part of P1 or a new sheet?).
20. **N3: bad `model_id` in `_rho` selection.** A `_rho` candidate whose TRAIN rows lack or mix `model_id` is recorded in `candidate_failures` and selection continues (as for a missing `rho_target` today). Proposal: abort selection instead, since it is a data defect, not a fit failure.
21. **Rental-1 report test.** `test_rental1_measurement_report_unchanged` fails since `3113c9e` (sample-size §6D.5 F3, §6D.6 G4) added `evidence_integrity` and `summary.integrity_failures`; every existing value is identical. Proposal: add the two keys to the test's skip list citing §6D.5/§6D.6, as the test already does for `send_to_queued` and `budget_record`.
22. **Top-up (I4) interpretations.** (a) The top-up freeze uses the A′ two-campaign calibration path like FINAL and checks equality with both DEV freezes (A1 checked 7B only; Q4 adds 3B cells). (b) 3B stages map to the same gate names: CL-MIX1-3B → R2.6, OPEN-DEV-3B → C_ADM. (c) The top-up has 20 one-seed cells (7B CL-MIX1 K01–K16 and OPEN-DEV RHO020/040/075/092; 3B CL-MIX1-3B K01–K16 incl. K12 and OPEN-DEV-3B RHO020/040/075/085); `V4_MAIN_RUNS` unchanged since top-ups are contingent. (d) The top-up's own qualify/preflight before its freeze is unspecified: does it qualify on itself like FINAL, or reuse the DEV opening (no copying, per §9.6)? Confirm (a)–(c), rule on (d).
23. **I5 digest sources.** Calibration files are checked against the source campaign's verified scenario freeze; DEV freezes against their recomputed `freeze_sha256`; the E3 sizes record against the config's `record_sha256`. Receipts are written outside the campaign tree. Confirm.
24. **H3 §5 permutation seed.** H3 §5 asks for "a fixed deterministic seed" without a value. A1 (`74aaa1f`) uses 20261207, the `PERM_SEED` of the signed evidence script `docs/evidence/h3-amendment-2026-12-07/scripts/pilot2_check.py`, with a per-run stream from SHA-256(seed, run id). Confirm or name another.
25. **A2 / Plan D Task 4 choices where the plan is silent** (`8c69db2`): with no qualified kernel S0 is NOT_FITTED (fit_s0 needs a winner); a missing λ̂_cap with a qualified kernel raises (no signed NOT_EVALUATED reason covers it); the R3.7 side check is scored on CL-MIX1 + OPEN-DEV NATURAL_EOS SELECTION rows (mirroring its TRAIN rows); `DevFit.s0_fit` is stored as the freeze payload `s0_identity` + `s0_status`. Confirm.

Progress (controller, 2026-12-08, continued): A1 partly `efb396f`, `785a5bd`, `5414ffb` (Q14 in the current FINAL Q1-state kernel; other evaluate.py sites are Plan D Tasks 3/10), `74aaa1f`; Plan D Task 13 moves into A8. A2 + Plan D Task 4 `5db14f5`, `8c69db2` (F4 null and `state_subset = ["c_adm"]` enforced per record 2 §2.3 item 3; 3B `fit_3b_v4`/`freeze_3b_v4` remain Plan D Task 6).
26. **A3/A4 choices where the records are silent** (`4776206`, `850392d`, `30d4a8c`): (a) "the receipt" of Q7 is the model-freeze receipt (v2, `g5_diagnostic` block covered by `receipt_sha256`; written by `freeze_v4`, Plan D Task 5); (b) `UNSUPPORTED_NO_ELIGIBLE_KERNEL` sits after a G1–G3 FAIL and before G6/G4/G7; eligible kernel = DevFit `selection_report` not null; (c) Q_adm diagnostic rows = every selection_family row (no state_qualified filter), frozen kernel as frozen, OLS with intercept on ln(1+Q_adm); (d) G5 producer refits S0 from re-read rows and requires equality with `DevFit.s0_identity`; QueuePolicy defaults (200 reps, seed 20261013). Confirm.
27. **Plan D tasks outside this batch plan.** The batch plan lists only what records 1/2 and H3 change. The rest of Plan D (Tasks 3 `rho_target` in the evaluate.py SELECTION/CRPS/B0/G5 paths — today a `_rho` winner gets `G5_RHO_WINNER_PENDING`; 5 `freeze_v4`; 6 3B fit/freeze; 7 source inventory incl. `pipeline_v4.py`; 10 `evaluate_final_v4`; 12 display; 14 DEV/FINAL tree producer) must also be done before (iii) the rehearsal through FINAL and before `analysis_code_hash` is frozen. Proposal: execute them under this approval in Plan D's order after A5–A9, as Category A (Plan D was approved with the sample-size record). Confirm.

Progress (controller, 2026-12-08, continued): A3 `4776206`; A4 `850392d`, `30d4a8c` (G5 diagnostic, D3 order per Q7, G5 status into the v2 receipt; `_rho` winner refused for G5 until Plan D Task 3).

## Round-2 answers (reviewer, 2026-12-08, relayed in chat)

- Q17, Q18, Q19 accepted as proposed. FINAL v4 `qualify --model <id>` runs A/B/C (labelled capacity set) and the two k = 16 replicates (seeds 1101/1102), and writes `qualification/final-start-capacity-<model>.json`. `collect` refuses a model's FINAL block without `final_block_may_start = true`, or without that model's qualify after the latest server restart. `estimate` still refuses FINAL. Extra time and cost against record 1 §8's 1.20 h go into P1. The operating order goes into a main-rental day sheet, an appendix of P1 that the reviewer reviews with P1; no step between the model blocks needs the researcher present. → task **I1b**.
- Q20 accepted: missing or mixed `model_id` in a `_rho` candidate's TRAIN rows aborts selection (no `candidate_failures` entry). → **F1**.
- Q21 accepted: skip `evidence_integrity` and `summary.integrity_failures` citing §6D.5/§6D.6, and assert that every old value is identical. → **F2**.
- Q22 (a)–(c) confirmed. (d): the top-up qualifies on itself like FINAL, only for the model(s) with topped-up cells: own preflight, A/B/C, two capacity replicates, ratio against the DEV opening. Above 5 %, no top-up is collected and the gate stays failed, reported. DEV's report is never copied. P1's top-up cap includes qualify. → **I4b**.
- Q23, Q24 confirmed.
- Q25 confirmed, with a test: with S0 = NOT_FITTED, the L1 and L1-const conclusions are still computed in full. → **F3**.
- Q26 (a), (b), (d) confirmed. (c): the Q_adm diagnostic uses the H3 §2 row filter (completed, state-qualified, NATURAL_EOS). → **F4**.
- Q27 confirmed: Plan D Tasks 3, 5, 6, 7, 10, 12, 14 run in Plan D order after A5–A9, Category A. The 2026-12-05 index rulings still apply: 3B manifest CARRIED_FROM_7B, E5 adapter per DR-2 R4.6, `rho_target` in FINAL scoring. `G5_RHO_WINNER_PENDING` must be gone before (iii), and (iii) or an integration test must exercise a winning `_rho` kernel from fit to FINAL scoring.
- Note: the reviewer accepted it with seven lines (records branch `fe1eb66`); it awaits the researcher's signature. I3 and the H3 replacement-run part start after that signature.

Order of the remaining work: F1–F4, I1b + I4b, A5–A9, Plan D 3 → 5 → 6 → 7 → 10 → 12 → 14, then (iii), G1, P1 (with the rental-day sheet).

Progress (controller, 2026-12-08, continued): F1 `5d86b36`, F2 `16c55ca`, F3 `6b7efb0` (L1/L1-const at the deepest existing level; Plan D Task 10 repeats it), F4 `971de83`; I1b + I4b `9a574d6` (one commit: shared code). Restart record: append-only `manifest/server-sessions.jsonl` (FINAL v4 and top-up only); `collect --model` runs one model's block. Not run end to end: the rehearsal needs I6 assets with the labelled set.
Sequencing (controller): A5 is built inside Plan D Tasks 9/10/12, since it needs `evaluate_final_v4`; A6–A9 go first.

## Open questions, round 3 (for the reviewer)

28. **Where FINAL's A/B/C runs (Q18 vs Q19).** candidate-main and the main manifest bind one two-model QUALIFIED `qualification-report.json` (`qualification_evidence_sha256`, re-checked by collect), and candidate-main comes before the first block. So A/B/C cannot sit inside each per-model `qualify --model` just before its block without re-issuing the manifest. Implemented (`9a574d6`): (a) plain `qualify` runs both models' A/B/C on the labelled set once before freeze; `qualify --model` runs only the two capacity repeats right before each block. Alternatives: (b) also single-model A/B/C in `qualify --model` (overhead gate code must accept one model); (c) re-issue the manifest per block (large change). Time (computed from `cost_model.closed_run` and the pilot-2 run table, not measured, server start not priced): repeats 2 × 2 models = 1.20 h (= R1 §8); A/B/C once +2.72 h / +5.95 USD → FINAL qualify 3.92 h / 8.58 USD at 2.19 USD/h; (b) +5.43 h → 6.64 h / 14.53 USD. Top-up including qualify: 7B only 3.46 h, 3B only 3.18 h, both 3.92 h under (a). Proposal: (a). Same for the top-up.
29. **F1 scope.** Q20 named missing and mixed `model_id`; a single *unknown* `model_id` still becomes a `candidate_failures` entry (caught in `fit_service`). Proposal: treat it as a data error too.

Progress (controller, 2026-12-08, continued): A6 `3dd842d`, A7 `4809fd5` (test only), A9 `7c48b88`; A8 `6eac21f`, `0ef8c50`, `9281c0f`, bundle `008bba2` (`docs/evidence/sample-size-planning-2026-12-08/`): in WP, P(at least one eligible kernel) = P(all TSV gates, c support to 16) = 120/120 (Wilson lower 0.969), above 0.8. Caveat: WP's service law is close to what the `_rho` kernels express, and G6 and the λ̂_cap estimation error are not modelled; the figure describes WP, not the A100. `run_world` waits for Plan D Task 14.

Progress (controller, 2026-12-08, continued): Plan D Task 3 `6c3ac6e` (`rho_target` and the stored clamp at every winner-model site incl. cache keys; `G5_RHO_WINNER_PENDING` removed; rehearsal identical after normalisation). Plan D Task 5 `1a48b8c` (`freeze_v4`, `v4_block`, `write_v4_freeze_bundle`, `read_verified_freeze_receipt`; the fitted-model identity now binds `rho_nom_clamp` for `_rho` models only, non-`_rho` digests byte-identical; rehearsal identical).
30. **Freeze with no eligible kernel (Plan D Task 5).** Plan D says a fit with no eligible kernel and an UNSUPPORTED contract is frozen with "the best-CRPS candidate, recorded as NOT_QUALIFIED". `freeze_v4` refuses it today (`NO_ELIGIBLE_KERNEL_OPEN`), because building it needs the non-eligible candidates scored on SELECTION (rows DevFit does not carry) and a choice the records do not make: does "best CRPS" rank the smeared or the unsmeared candidates? This is an estimator choice. Proposal: best online CRPS among all six kernels as fitted (smeared where the fit smears, the same objects `select_service_family_v4` scores), recorded NOT_QUALIFIED, with FINAL conclusions labelled descriptive. Rule, please.

Progress (controller, 2026-12-08, continued): Plan D Task 6 `851bd0c` (`fit_3b_v4`/`freeze_3b_v4`, CARRIED_FROM_7B report bound by digest, 3B never scores SELECTION, 3B `_rho` refit on OPEN-DEV-3B TRAIN with clamp 0.20–0.85, E5 hashes only; rehearsal identical). E5 adapter stays in Plan D Task 8.
31. **3B freeze choices where the records are silent (`851bd0c`).** (a) The 3B queue contract is the parent's FROZEN_WP5 exactly (DR-2 R4.6 "the K rule frozen on 7B is kept") or UNSUPPORTED with a reason; Plan D's `FROZEN_3B` is defined nowhere. (b) `parent_selection_report_sha256` hashes the 7B report payload without `winning_model` and `scoring_mode`, so the 3B manifest can check its carried fields alone; the full binding is `parent_manifest_sha256` + `verify_carried_manifest`. (c) The 3B receipt's G5 status is NOT_EVALUATED (`G5_NOT_EVALUATED_3B`; no 3B SELECTION under DR-4). Also noted: under the N3 clamp check a 3B `_rho` refit with fewer than 4 loads is refused at freeze, so the A6 `gamma_rho_identified: false` flag can never reach a frozen receipt. Confirm (a)–(c).

Progress (controller, 2026-12-08, continued): Plan D Task 7 `61fbee3` (inventory 11 → 23 files, the v4 import closure, `analysis_code_hash()`); controller ruling: the freeze-input modules `wp5_gates`, `coverage_gates_v4`, `h1b_scv1` added too (`8b3de7d`, Category A, binds more). Plan D Task 8 `697623e` (per-model deadline grids, v4 E5 CALIBRATED; two v4 expectations in `test_adapter.py` changed ZERO_SHOT → CALIBRATED, citing signed DR-2 R4.6; v3 unchanged; rehearsal identical). Controller reading of Q27: Plan D Tasks 8, 9, 11 are prerequisites of Task 10 in Plan D's order and run under the same Category A approval; reported here for the reviewer.

Progress (controller, 2026-12-08, continued): Plan D Task 9 + A5 per-run part `7acf01f` (`measured_run`, `predict_run`, `oracle_scenario`, `fit_emp_pmf_from_dev` on TRAIN only, `h2_decomposition_v4` with identity to 1e-12; rehearsal identical).
32. **M3-empPMF choices where the records are silent (`7acf01f`).** (a) An attempt's L_bin comes from its served `input_tokens` with the signed slice bins (R3 keeps every prompt inside its bin). (b) "Capped" PMF over 0..M with the mass at M as in the hazard; an attempt whose M exceeds the TRAIN cap, or whose L_bin has no TRAIN rows, has no empPMF prediction (no fallback is signed); since M3-empPMF is diagnostic, Task 10 reports that run as NOT_EVALUATED for the decomposition rather than aborting. (c) M3-oracle spends the same uniform as M3-online on N (DR-2 R4.5 common random numbers); an unresolved attempt is drawn as M3-online and counted. (d) The empirical PMF is refitted from DEV TRAIN rows at FINAL scoring and bound by `train_split_sha256`, not stored in DevFit or the manifest (no digest change). Confirm.

## Round-3 answers (reviewer, 2026-12-08, relayed in chat)

- Q28: option (a); note line 6 updated with the figures (records branch `24265df`); figures go into P1.
- Q29: an unrecognised `model_id` stops selection too. → **F5**.
- Q30: no "best-CRPS" candidate. Per record 2 §1.1, with no eligible kernel `freeze_v4` freezes no M3 model and does not refuse the freeze; M3 = `UNSUPPORTED_NO_ELIGIBLE_KERNEL`; H2, RQ3, e_spec/e_cond, G5, H3 NOT_EVALUATED with a reason; L1 and L1-const frozen and scored on FINAL. Plan D sentence fixed. Test: a DevFit with no eligible kernel reaches `evaluate_final_v4` with full L1/L1-const conclusions. → **F6**.
- Q31: (a) confirmed if 3B's `max_supported_c_adm` is computed on 3B's own fit rows per F3, not copied from 7B; failing support → 3B M3 UNSUPPORTED with a reason (report whether the code does this). (b), (c) confirmed; manuscript note: for 3B never write "M3 is good enough", only FINAL figures with the NOT_EVALUATED G5 label. Clamp check: a `_rho` candidate whose fit rows' ρ_nom min/max differ from the signed range is excluded with a reason; this never blocks freezing/scoring L1 and L1-const; tests for 7B and 3B; keep A6's flag as a defence. → **F7**.
- S11 result recorded with its limits.
- Q32 (a) confirmed; outside-every-bin handled as (b). (b) confirmed with: a dedicated M3-empPMF exception type only (no generic ValueError catch); check the run's attempt list before simulating, report reason and attempt count; the e_cond > 0 comparison uses exactly H2's run set at that load, else NOT_EVALUATED (no subset); report `n_rows_by_l_bin`. (c) confirmed (DR-2 R4.5) with: a property test for all three families (oracle given online's N reproduces online's S per attempt); `oracle_fallback_attempts` per run in the FINAL report, noted beside H2 if non-zero at 0.85/0.92; say whether a kernel can be called in one variant and not the other (e.g. simulated timeout in queue) and, if so, record it as a limitation. (d) confirmed plus: at the 7B freeze, fit the empPMF once and write `emp_pmf_sha256` + `n_rows_by_l_bin` as a side file in the freeze bundle (outside DevFit/manifest); at FINAL the refit must match, else M3-empPMF NOT_EVALUATED; a fit failure at freeze makes M3-empPMF NOT_EVALUATED and the freeze continues. → **F8**.
- The four red stale-descriptor tests are recorded under G1; list their ids in the G1 report.

Order: Task 10 (running) → F5–F8 → Plan D 11 → 12 → 14 → (iii), G1, P1.

Progress (controller, 2026-12-08, continued): researcher SIGNED the clarification note (records branch `a09b36b`, version `24265df`, seven lines; PB2 dropped); I3 and the H3 replacement-run part are unblocked. Plan D Task 10 + rest of A5 `7c9eed3` (`evaluate_final_v4`, `evaluate_e5_v4`, B1 floors, H1/H1b/H2/H4, RQ3, decomposition with secondary e_cond, CRPS, λ_max, E6, S7/M8 wiring; a `_rho` winner walks fit → freeze → G5 → FINAL scoring in a test; rehearsal identical). F5–F8 running.
33. **Task 10 choices where the records are silent (`7c9eed3`).** (a) `evaluate_final_v4` takes the verified v2 freeze receipt as the source of the G5 status. (b) Sensitivity block: one bootstrap seed per cell shared by all models; an attempt counts as completed when T ≤ 300 s (R6.4), never censored. (c) λ_max: the PASS range is the contiguous E3 loads from the lowest PASS load; λ per load = mean `planned_rate_rps` of that cell. (d) Fig. 3 curves on ρ 0.05–0.95 step 0.05, λ = ρ·λ̂_cap, points with λ ≥ μ(K) dropped. (e) CRPS pooled over all evaluated 7B FINAL runs (E3 and E6) and per cell, weights = eligible rows per run. (f) Missing μ̂(c) → L1/L1-const `NOT_EVALUATED_NO_MU_HAT`. (g) Frozen FINAL runs not supplied are listed, not refused (completeness is Plan C's gate). (h) H2 is UNDECIDED when a load has fewer than 3 runs (no interval), unless the other load already rejects. Confirm.

## Round-4 answers (reviewer, 2026-12-08, on Q33)

- (a), (c), (h for H2) confirmed. Manuscript: AT_UPPER_END_OF_RANGE is written "λ_max ≥ value".
- (b) confirmed; print the not-completed attempt count per cell beside the sensitivity block. (d) confirmed if the curve axis uses exactly the λ̂_cap FINAL's `planned_rate_rps` used (report which). (e) fix: pooled CRPS over E3 runs only; E6 per cell only. (f) confirmed; question whether the pre-FINAL gate stops when `mu_hat_used` has a null — if not, P1 lists it as a stop-and-ask point before the FINAL block. (g) at the FINAL-opening tool: `frozen_final_runs_not_given` must equal the ledger's non-COMPLETED set (else refuse; report each run's loss reason), and a bundle outside the frozen FINAL schedule is refused (report whether `build_queue_scenario` does it); point to the run-completeness check or add it to I5. (h) H4: UNDECIDED when below-0 intervals < 3 but below-0 + loads without interval ≥ 3; test. → **F9**.

Progress (controller, 2026-12-09): F5 `7ef0065`, F6 `c147f16` (no-kernel freeze: null kernel, M3 `UNSUPPORTED_NO_ELIGIBLE_KERNEL`, L1/L1-const scored in full end to end), F7 `f803630` (ρ_nom range exclusion, 7B and 3B), F8 `9f5a6fe` (`EmpPmfUnsupportedError`, H2-run-set rule, `n_rows_by_l_bin`, oracle CRN property test for six kernels, `oracle_fallback_attempts_by_run`, `emp-pmf-v4.json` side file). F8 (c3) finding: the kernel is called once per attempt per replication in both variants (FCFS, no simulated timeout; 300 s applied afterwards), except when one variant hits `UnsupportedStateError` (C_adm above `max_supported_c_adm`) and the other does not; this needs `max_supported_c_adm` < K, impossible for 7B (16 = K), possible for 3B after F7 (a); recorded as a limitation. F7 (a) found the 3B freeze copied 7B's `max_supported_c_adm`; the fix (3B support from the rows `g3_support` uses for external3b) changes two existing expectations as Q31 (a) requires; in progress.

Progress (controller, 2026-12-09, continued): F7 (a) `ad19df6` (3B `max_supported_c_adm` from the gate's `g3_support` on 3B rows; one expectation changed per Q31 (a)). F9 `365452c`: (b) not-completed attempts in each sensitivity block; (e) pooled CRPS over E3 only (one expectation changed per Q33 (e)); (h) H4 UNDECIDED rule; (g) `final_run_completeness_v4` + `score_final_v4` (schedule membership and schedule hash, ledger digest, `frozen_final_runs_not_given` = ledger non-COMPLETE set, loss reasons); (d) the Fig. 3 axis now uses FINAL's λ̂_cap (`final_lambda_cap_v4`).
Answers to the reviewer's questions in Q33: (d) the axis used DEV's λ̂_cap (`diagnostics_v4._capacity`, DEV `capacity-main7b.json`) while FINAL's `planned_rate_rps` uses FINAL's own `capacity-main7b.json` (`nvidia_calibration.freeze_rates_and_deadlines`); I5 `copy-calibration` makes them byte-identical, but nothing in the analysis checked it; now the axis takes FINAL's value and reports equality with DEV. (f) No: with μ̂ NOT_QUALIFIED, `mu_hat_used` is frozen with nulls and nothing stops; L1/L1-const become `NOT_EVALUATED_NO_MU_HAT` and H1/H4 NOT_EVALUATED → P1 lists it as a stop-and-ask point before the FINAL block. (g) `evaluate.build_queue_scenario` (under `FROZEN_CONCRETE_SCHEDULE`) already refuses a run not in `final_schedule_sha256_by_run` or with a different schedule hash; the adapter's `final_bundles` had a partial completeness check (excluded runs refused unless `allow_excluded_runs`), not tied to `frozen_final_runs_not_given`; F9 adds the tied check, so I5 gains only "Task 11's `evaluate` calls `score_final_v4`". Gap: the completeness check covers the 7B schedule (E3, E6) only; E5/3B coverage goes into Plan D Task 11.
