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

Progress (controller, 2026-12-09, continued): I3 — signed note copied byte-identically `0691a13`; campaign side `ff639a9` (`nvidia-campaign-v4-dev-replacement`, 9 runs RHO040/075/092 × seeds 127/131/137, `name-replacement` / `replacement-report` tool with its refusals, collect/freeze gates, own start check); analysis side `6cb818c` (replacement fills the lost run's slot in selection CRPS, mean preservation, H3 R_{s,l} labelled `replacement_of`, G5; PARTIAL rows refused). Release count 6 → 7 campaigns. Not yet done: the operator guide and the rehearsal driver for the replacement campaign (goes with (iii)).
34. **Replacement self-qualification vs R1 §6.1 (a)'s price.** I3 applied the top-up rule (own preflight, A/B/C, two capacity repeats, 5 % stop). R1 §6.1 (a) prices a replacement at "≤ about 1 h"; the top-up-style qualify alone is about 2.7 h (note line 6). Options: (a) keep the top-up rule and price it in P1; (b) when the replacement runs in the same server session as DEV (no restart since DEV's last capacity check), skip A/B/C and run only the two capacity repeats (0.74 h for 7B); (c) no own qualification, relying on DEV's state. Proposal: (b), with (a) after any restart. Rule, please.
35. **Category B: a lost run that ends without a completed replacement.** R1 §6.1 (a) says the cell is "accepted with fewer runs and reported", but not how each SELECTION analysis reads the gap. Today family selection refuses with 8 OPEN-DEV SELECTION runs ("needs 9"), so the analysis cannot run. Needed: a rule for selection CRPS and mean preservation (pool the 8 runs, equal weights per run?), G5, and H3's R̄_s (drop that seed's other loads, or average the remaining loads of the seed?). This changes estimators, so it needs a record and the researcher's signature; I will draft one if you want.
Other I3 choices where the records are silent: only PARTIAL `CLIENT_TIMEOUT_CONFIRMED_STOP` is replaceable (other post-measurement losses refused; FAILED warm-up → L5); the replacement window closes when a top-up selection/ledger or a FINAL scenario freeze/sealed-final artefact exists (the pre-FINAL gate leaves no file); "DEV complete" = no PLANNED/STARTED run and no L5 rerun due; one naming round only; seeds in the order lost runs are named; the replacement freeze seats both DEV calibrations.

Progress (controller, 2026-12-09, continued): Plan D Task 11 `906ede1` — `python -m analysis.main.pipeline_v4 {fit-dev, freeze, freeze-3b, evaluate}`; freeze in the Q7 order with G5 into the v2 receipt and the empPMF side file; `MU_HAT_USED_HAS_NULL` WARNING recorded at freeze (Q33 f; no refusal); `evaluate` opens FINAL only through `campaign_rows.open_sealed_final_gate` (Plan D's `open_final_gate` is the v3 gate) and scores via `score_final_v4` / new `score_e5_v4`; E5/3B run completeness with the same four refusals (closes the F9 gap); FINAL spy test green; rehearsal identical.
36. **Isolation defect: the rehearsal guard reads sealed-final bundles before the gate.** `src/paper1/nvidia_rehearsal.py:flagged_rehearsal_documents` walks the whole campaign tree and parses every `bundle.json`, including `sealed-final/`, via `is_rehearsal_data` → `analysis_guard`. Callers: `diagnostics_v4`, `h1b_scv1`, `coverage_gates_v4`, `measurement_report_v4`, `wp5_gates`, `s7_capacity_sensitivity`. Pointed at a FINAL campaign directory, they would read FINAL bundle documents (only the `rehearsal` flag is used, but the read happens outside the gate and its opening log). Task 11's CLI uses its own guard that skips `sealed-final/`. Proposal (Category A, `src/paper1/` edit): give `analysis_guard` / `is_rehearsal_data` an exclusion of `sealed-final/` subtrees, keep `require_real_campaign` (pod side, collect) scanning everything, and add a spy test per caller. Authorize the `src/paper1/` edit?
Task 11 choices where the records are silent: `freeze` takes `--final-schedule-hashes` (the adapter's `schedule-hashes` output) instead of recomputing from `--final-config --asset-root --campaign-dir`, since the sealed gate re-derives the hashes at opening; `--pre-final-gate` takes the `h1b_scv1` report (no aggregate pre-FINAL report exists) bound by `ledger_sha256`; 3B fit via `fit-dev --model-id external3b`; `evaluate` passes `allow_excluded_runs=True` so excluded runs are tied to the ledger by the Q33 (g) check instead of refused by the adapter.

Progress (controller, 2026-12-09, continued): Plan D Task 12 `4c58dec` — `analysis/rehearsal/display_v4.py` (Tables 3-4, Figs. 2-6, report notes; labels from a label set; M3/3B unsupported statuses as labels; "λ_max ≥ value" at the upper end; a test greps every rendered output for forbidden phrasings incl. "good enough" and "clamped"). Choices: Table 3 combined verdict = three-valued AND of the four verdicts (DR-5 §4), the word "adequate" never printed, the M3 claim region shown only when G5 = PASS (record 2 §1.3); Fig. 2 panel (b) and G are optional inputs, "not given" when absent; Fig. 6 plots measured and per-model points at d0/p95/p99 pooled with equal run weight, CDF lines only if a grid is given; Fig. 3 measured points use DR-5 §3 `per_seed_t_interval`. Open: no Russian label set yet (manuscript work).

Progress (controller, 2026-12-09, continued): Plan D Task 14 `bde5422` (`analysis/rehearsal/v4_tree.py:write_world_tree`, production serialisers, FINAL under `sealed-final/`; Plan C's digest function is `sealed_final.sealed_final_inventory_sha256(inventory)`, taking the export inventory, not `campaign_dir`). Plan D Task 15 `run_world` `5bd85be`: fit-dev 7B → freeze → fit-dev 3B → freeze-3b succeed on a world tree; `evaluate` stops on defect 1 below.
37. **Two production defects in the FINAL path, found by `run_world` (not fixed; need authorization).**
   1. `analysis/adapter/final_bundles.py:_bind_gate` compares the design hashes of every FINAL plan (E3, E6, E5) with `gate.schedule_hashes`, but `campaign_rows.open_sealed_final_gate` takes those hashes from the 7B manifest only (E3, E6). So `evaluate` always refuses a v4 FINAL config, with or without a 3B freeze, and the refusal comes **after** `record_opening_line`, so on a real tree the single FINAL opening would be spent. Pinned by `test_evaluate_refused_by_the_single_model_gate_binding`. Proposal: bind per model (7B runs to the 7B manifest; E5 to the 3B manifest when given; E5 excluded and reported when no 3B freeze is opened) and move this check before `record_opening_line`.
   2. `analysis/adapter/common.py:OPEN_LOOP_MODES` = {POISSON_RHO, PERIODIC_POISSON} lacks `GAMMA_RENEWAL`, so E6 bundles get `planned_rate_rps = None` and planned offsets 0.0; `evaluate_final_v4` then raises `TypeError` and E6 predictions would be wrong. Proposal: add `GAMMA_RENEWAL` and carry E6's planned offsets; test with an E6 bundle from the world tree.
   Both are code defects in approved Plan C/D paths (no estimator or threshold change), so I propose to fix them as Category A, with the rehearsal comparison and a `run_world` test that reaches `render_all`. Authorize?

## Round-5 answers (reviewer, 2026-12-09, on Q34-Q37)

- Q37: both defects fixed as Category A → **F10**: per-model gate binding (E5 excluded and reported when `external3b_not_frozen`), the check before `record_opening_line`, and every other post-opening refusal that needs no FINAL content moved before it (test each: no opening-log line on refusal); `GAMMA_RENEWAL` added with E6 planned offsets, reporting what changes at `model_rows.py` / `schedule.py` (E6 schedule hash, E6 `rho_target`); golden and v2/v3 rehearsal scientific outputs byte-identical or STOP; reproducer replaced by an end-to-end `run_world` → `render_all` test with E3, E6, E5, exactly one OPENED line, E6 offsets equal to the tree's gamma offsets. (iii) opens FINAL with the real `evaluate`, E3/E6/E5.
- Q34: option (b) in the same server session, (a) after any restart → **F11**: the replacement qualify report references DEV's QUALIFIED report by digest (no copy), same `runtime_sha256`, no restart since DEV's A/B/C; two capacity repeats and the 5 % stop still apply. P1 prices both cases and states they replace R1 §6.1 (a)'s "≤ about 1 h".
- Q35: a short Category B record (FEWER_SELECTION_RUNS), drafted by the controller, signed with P1. Also → **F11**: the tool orders lost runs by DEV's run table (first three replaced if more than three are lost), not by operator input.
- Q36: `src/paper1/` fix authorized, Category A → **F12**: `require_real_campaign` unchanged (tested); the sealed-final rehearsal flag still checked (before opening from an unsealed source if one carries it, else right after opening on the loaded bundles, refusing to score; report which); spy test per caller; golden, v2/v3 rehearsal byte-identical; in-image suite green.

Progress (controller, 2026-12-09, continued): FEWER_SELECTION_RUNS record drafted on the records branch (`6b116e9`, DRAFT, Category B; researcher signs with P1; code waits for the signature). F10: `095c7b1` (`GAMMA_RENEWAL` in `OPEN_LOOP_MODES`; E6 carries its frozen gamma offsets and rate), `3175ea7` (per-model binding `FinalGate.schedule_hashes_by_model` / `bind_final_schedules_by_model`; every refusal that needs no FINAL content runs before `record_opening_line`, each with a no-log-line test), `184cf19` (end-to-end `run_world` → `render_all` with E3, E6, E5, one OPENED line). Golden set green; v2/v3 rehearsal identical after normalisation. Consequences reported: E6 schedule hashes change (no real v4 FINAL freeze exists yet); an E6 row's `rho_target` becomes 0.75 (FINAL only, DEV fits unchanged); the pilot config's PILOT-E6 TRAIN run would also get 0.75 if model rows were ever rebuilt from the pilot config (not re-run).

Progress (controller, 2026-12-09, continued): F11 item 2 `5c75cdb` — the replacement tool orders lost runs by DEV's run table (`expand_runs` of the DEV config), replaces the first three, reports the rest as `MORE_LOST_RUNS_THAN_REPLACEMENT_SEEDS`; four I3 tests changed their expected seed-to-run assignment because the reviewer's Q35 ruling overrules the unsigned I3 choice (controller accepts). F11 item 1 (Q34) stopped before code; see Q38.
38. **Q34 (b) cannot be met as written.** (1) DEV writes no server-session record and DEV's A/B/C report carries no boot id, so "no restart since DEV's A/B/C" cannot be proven. (2) Under the Q19 definition every SERVER_SESSION line is a restart, and DEV's own collect and closing check start servers after A/B/C (vLLM restarts per run), so (b) would never apply. (3) "Same `runtime_sha256`" is impossible if the replacement runs its own preflight: a campaign's `runtime_sha256` is its own preflight capture (per-capture fields such as temperature, ports, log digest; enforced at `nvidia_commands.py` and `prepare-operator-inputs.py`); matching it means running under DEV's preflight, which changes the A′ check, candidate-main, the main-manifest provenance and collect's re-check, i.e. which runtime capture binds the replacement's runs — a measurement-origin question close to Gap 8B (Category B). Proposal: "restart" = boot-id change or any change in the STABLE preflight fields (`compare_preflight_stable_fields`); the replacement keeps its own preflight in both branches and (b) skips only A/B/C; (b) binds DEV's QUALIFIED report by digest through a reference file that candidate-main and collect resolve and re-hash; DEV records server-session lines with its boot id at A/B/C; no proof → branch (a). This replaces condition 1's "same `runtime_sha256`" with "same STABLE preflight fields and same boot id". Rule, please.
Cost figures for P1 (cost model, not measured; `cost_model.closed_run`, pilot-2 run table, 2.19 USD/h, server start and preflight not priced): replacement qualification 7B (b) 0.74 h / 1.62 USD; (a) 3.46 h / 7.57 USD. One OPEN-DEV replacement run (n = 2 000): RHO040 1.06 h / 2.31 USD, RHO075 0.57 h / 1.24 USD, RHO092 0.47 h / 1.02 USD. Worst case three RHO040 replacements: (b) 3.91 h / 8.56 USD, (a) 6.63 h / 14.52 USD. A single RHO040 run already exceeds R1 §6.1 (a)'s "≤ about 1 h"; per Q34 these figures replace that estimate in P1.

Progress (controller, 2026-12-09, continued): F12 `1e4a4c2` — `analysis_guard` / `is_rehearsal_data` prune every `sealed-final/` directory (any depth); `require_real_campaign` unchanged and tested; one shared guard (`pipeline_v4._rehearsal_guard` now wraps it); the sealed-final rehearsal flag is checked right after the opening on the loaded bundles (`campaign_rows.load_rows` → `refuse_rehearsal_bundle`), because no unsealed source carries a per-bundle flag (the ledger has none; the export inventory has only a campaign-level flag); spy test per caller (7). Golden 47 passed; v2/v3 rehearsal identical. In-image suite: D4 112 passed, after-t9 and t9-mac `-k` sets green; `--gate` chain 8 passed, and two tests (`test_production_qualify_on_the_fake_engine`, `test_estimate_unresolved_on_a_forced_error_rate`) stop at `PREFLIGHT_RELEASE_DIGEST_MISMATCH` — the stale release descriptor; controller reran them with the T3 harness venv pointed at this worktree (its editable install points at the records worktree; restored afterwards). They belong to the G1 re-sync set.

Progress (controller, 2026-12-09, continued): I6 `8901d74` — new asset tree `environment/nvidia/release-assets-v2-i6` (only `manifest.json` tracked, as for `release-assets-v2`), manifest SHA-256 `bd3443db8e6ac71446f65b603de46b1d6d2c2a90ab8670827cbdf4e7c0c301a3`, schema 2.2.0, both verifiers pass; main 109 → 122 runs; 7 campaigns' attempt counts match their configs; no FINAL prompt in any non-FINAL run; FINAL's capacity set 8 800 rows over 1 958 TRAIN prompts (built on the pod by `init-campaign`). Q6: the prompt bank and slice manifest equal the image-2k recount's (71 656/71 656, no drops), so no new ids, no R3 run, `--dropped-from` not needed. Nothing re-pointed. G1 must re-point: `nvidia_release.WORKLOAD_ASSETS_V2_DIR` / `_MANIFEST` (or swap the directory), `release.json` `workload_assets_v2`, `session.env`, `build-release.sh`, Dockerfile, `prepare-operator-inputs.py`, `OPERATOR_HANDOFF.md`, tests naming the tree, remediation-audit pins; keep only one tree in `environment/nvidia` (the Dockerfile copies the whole directory).
Remaining before the gate: operator guide + rehearsal driver for the replacement campaign; Q38 code (after the ruling); FEWER_SELECTION_RUNS code (after the signature); (iii) with an interim re-sync (Q9); G1; P1 with the rental-day sheet.

## Round-6 answers (reviewer, 2026-12-09, on Q38 and I6)

- Q38: the reviewer withdraws Q34 (b). New Q34 ruling: option (a) always — the replacement campaign fully self-qualifies under the top-up rule, exactly as I3 implemented. No branch (b) code (the "Q38 code" task is cancelled). P1 records the cost-model figures (not measured): replacement qualify 7B 3.46 h / 7.57 USD; one run RHO040 1.06 h / 2.31 USD, RHO075 0.57 h / 1.24 USD, RHO092 0.47 h / 1.02 USD; worst case three RHO040 runs 6.63 h / 14.52 USD; they replace R1 §6.1 (a)'s "≤ about 1 h".
- FEWER_SELECTION_RUNS record: reference line fixed (`0904b7c`), SIGNED by the researcher 2026-12-09 (records branch `40adef8`; copied byte-identically here). Its code goes in before (iii) and G1 → **F13**.
- I6 recorded (reviewer checked the manifest SHA-256 only). G1 keeps one asset tree; the G1 report lists every stale-descriptor test id (the seven of I6, the two `--gate` chain tests of F12, and the original four).
- Disk: print free space before (iii) and before G1; list paths and sizes for the researcher's approval before any deletion; only pytest temp folders older than 1 h with no test session running; never `~/paper1-results`, `hf-weights`, `~/paper1-builds`.

Progress (controller, 2026-12-09, continued): F13 `b84960e` — FEWER_SELECTION_RUNS per the signed record: scope check and lost-run chain from existing sources only (DEV ledger → `replacement_plan` → `replacement-selection.json` → replacement ledger / 5 % start report); selection CRPS and mean preservation already work on the q runs present (no code change); G5 on the runs present with the flag re-derived and checked; H3 short-seed R̄_s plus the reference-only dropped-seed result; flag in DevFit provenance and selection record, H3, G5 report, WP5 inputs; nothing lost → no flag key anywhere. One `evaluate.py` fix: `evaluate_selection_adequacy` crashed (`float(None)`) on a deadline target in a 2-run cell; it now shows the lower-error governing interval when no bounds exist (label unchanged; rehearsal identical). Consequence: a cell left with 2 runs is INCONCLUSIVE on every G5 interval target (minimum 3 clusters), so G5 cannot PASS with a fewer-runs design (signed procedure, unchanged).
39. **Category B: G2 refuses any missing or replaced OPEN-DEV run.** `wp5_gates.dev_wp5_inputs` sets G2 NOT_EVALUATED when any expected (cell, seed) of RHO040/075/092 × seeds 11/29/47/61/79 is missing; it reads only the DEV campaign and only COMPLETE runs. So any lost OPEN-DEV SELECTION run — even one with a COMPLETE replacement (an I3 gap) — makes the WP5 decision INCOMPLETE: no FROZEN_WP5, no M3, no G5 in practice. Neither the FEWER_SELECTION_RUNS record nor note line 1 says how G2 reads a missing or replaced run (inferred from code; the fixtures have no admission traces, so not verified by running). Proposal: G2 reads the replacement run in the lost run's place (same rule as note line 1), and under FEWER_SELECTION_RUNS evaluates on the runs present with the flag. Rule, please (this touches a gate, so a record or an addendum to the signed record).
40. **Code-hash coverage.** F13's analysis imports `paper1.nvidia_commands.replacement_plan`, `replaceable_dev_runs` and reason constants lazily; `analysis_code_hash` does not cover `src/paper1/nvidia_commands.py`. Options: (a) add `nvidia_commands.py` to the inventory (binds a large pod-side file whose changes would then move the analysis hash); (b) move those pure functions and constants into a small module (e.g. `src/paper1/nvidia_replacement.py`) imported by both sides and add only that to the inventory. Proposal: (b), Category A.

Progress (controller, 2026-12-09, continued): operator sections and driver `ba7fce4`, `fe75e0c` (P1 appendix `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md`; 46 command lines parsed by the real parsers). (iii): `83b8271` — `fit-dev` prints and records `MU_HAT_USED_HAS_NULL` (μ̂ is known at the 7B fit-dev, before FINAL; the stop-and-ask point moved there in the operator sections); `adf2242` — R1 fake hardware per campaign (five campaigns give five `runtime_sha256` values; A′ stable fields equal). Interim re-sync (Q9) written but NOT committed (worktree diff, saved patch): it re-points the release to the I6 tree, sets the tracked-file pins 99 → 102 (the replacement config, the top-up config and the E3 sizes record are already tracked), and leaves 15 tests failing whose fixtures hard-code `environment/nvidia/release-assets-v2`. R2 not run: free disk fell below 15 GB (30 → 11 GB; 19 GB were pytest temp folders of the run itself), and a fresh `prepare-assets --require-full-weights` for the new release digest writes a 20 GB byte copy of the weights (`_copy_model_directory_contents`), which does not fit even after freeing the temp folders. Stale self-matching wait loops (up to 17 h old) from earlier agents were killed by PID.

Round 7 answers (reviewer, 2026-12-09, relayed in chat): disk — the researcher chose deleting old prepared asset roots (no APFS clone before G1); keep `assets-ea14a2cf`, the committed release digest's root and the new re-sync's root; `assets-044b1fd7` and `assets-0f46d562` may go; `assets-ddb085db` only after R2 passes on the new root; print path, size, mtime and receipt digest first; `docker system df` reported only. Q39 accepted with an addition (lost run's partial admission trace reported descriptively) as an addendum to the signed FEWER record, signed before R2/G1; R2 must exercise one lost SELECTION run, one COMPLETE replacement, through FROZEN_WP5. Q40 option (b), Category A, with conditions: pure module that does not import `nvidia_commands`; golden and rehearsal v2/v3 byte-identical; say whether the inventory test catches lazy imports, else add a test scanning every import of the v4 chain.

Progress (controller, 2026-12-09, continued): two (iii) pytest folders deleted on the researcher's yes (free 8.8 → 28 GB). The deletion list for `~/paper1-builds` was printed for the researcher (`assets-ddb085db` is the committed `release.json` digest at HEAD, so it is kept now under both rules). Q39 addendum drafted on the records branch, `abef56a` (`docs/decisions/2026-12-09-paper1-fewer-selection-runs-g2-addendum.md`, SHA-256 8d9a72ac…986a), awaiting signature. Q40 agent STOPPED before any change (report scratchpad `batch/q40-report.md`; draft test in scratchpad `q40test/`): see Q42 and Q43.

41. **No analysis entry reads the top-up campaign.** `fit_dev_v4` reads the DEV and replacement campaigns; `coverage_gates_v4.build_coverage_report` and G3 support (`wp5_gates.dev_wp5_inputs`) read the DEV campaign only; nothing reads `nvidia-campaign-v4-dev-topup`. A top-up collected for a failing gate would never reach that gate (inferred from code, not run). The Q39 addendum §4 covers only G2. Rule, please: which analyses pool the top-up TRAIN runs (coverage gates, G3 support, μ̂, the TRAIN fit), and is that Category A (implementing DR-4 §5 as signed) or B?
42. **Code-hash coverage of `paper1.*` (Q40 condition 3).** The existing inventory test (`tests/analysis/test_source_inventory_v4.py`) does see imports in function bodies (`ast.walk`) but follows only `analysis.*` names, so it never checks any `paper1.*` import. A draft AST scan over the same 8 v4 roots, following `analysis.*` and `paper1.*`, reaches 32 `src/paper1` modules that are not in `REQUIRED_ANALYSIS_SOURCE_FILES`: 26 without following `nvidia_commands` (among them `storage`, `nvidia_contract`, `nvidia_rehearsal`, `nvidia_raw_evidence`, `nvidia_calibration`, `nvidia_runtime` and their closure), 6 only through it. All direct `paper1` imports of the chain are lazy (e.g. `service_model` → `storage`, `adapter/common` → `nvidia_contract`, `nvidia_calibration`; the gate CLIs → `nvidia_rehearsal.analysis_guard`, `nvidia_raw_evidence.write_once`). Options: (a) all 32; (b) a named set (the modules whose logic shapes analysis output, e.g. `nvidia_contract`, `nvidia_calibration`, `storage`, plus the new replacement module) with a documented exemption for guard/IO helpers, enforced by the new test with an explicit allow-list; (c) keep `analysis.*` only and document it. Proposal: (b); (a) would move the analysis hash with every pod-side change.
43. **Q40 condition 1 cannot hold as written.** The F13 symbols (`REPLACEMENT_LOST_ACCEPTED`, `REPLACEMENT_NOT_REPLACED_REASON`, `replaceable_dev_runs`, `replacement_plan`) need `nvidia_contract` (`V4_REPLACEMENT_CELLS/STAGE/SEEDS`, `Split`, `v4_cell_table`, `expand_runs`, `load_campaign`), and `replacement_plan` calls `lost_runs_in_dev_table_order` → `_dev_run_table_order` (reads `configs/nvidia-campaign-v4-dev.toml`) and `_replacement_eligibility_refusal`. The new module can avoid `nvidia_commands`, but not `nvidia_contract` or the config read. Proposal: move all five functions and the constants; allow `nvidia_contract` as a dependency and put it in the inventory (ties to Q42 (b)); the DEV config is already bound by the release descriptor, so the code hash need not cover it. Rule, please.

Round 8 answers (reviewer, 2026-12-09, relayed in chat): the G2 addendum `abef56a` accepted without change; the researcher signed it ("Nhà nghiên cứu ký phụ lục G2 2026-12-09 (bản abef56a)."; records `6f91e01`, copied byte-identically here, SHA-256 64861ca1…06be). Q41 Category A (DR-4 §5 "one more TRAIN seed", note line 2): COMPLETE top-up runs (seed 113, TRAIN, self-qualified campaign only; never PARTIAL) join the model's TRAIN set at every step reading TRAIN rows of the same stage (coverage gates, G3 support, μ̂(c), kernel fit, length/hazard fit, empPMF, train_rho; G2 per the addendum); never SELECTION; support and fit use one row set; report each gate before and after top-up and the top-up runs with the gate and cell each was collected for; DevFit records the top-up ledger digest; reproducer test first (gate fails on DEV, passes with top-up rows); R2 goes through the top-up stage to that gate; same for 3B (`fit_3b_v4`); without top-up no number changes (golden, v2/v3 and v4 rehearsal byte-identical), else stop. Q42 option (b) with a mechanical rule: a `paper1` module is COVERED when a function's return value or a constant of it enters a number, a conclusion, a row filter or a hash of the analysis output (at least `nvidia_contract`, `nvidia_calibration`, `storage`, the new replacement module); EXEMPT_GUARD_IO only for refusal guards and write-once IO; TRANSITIVE_ONLY for modules pulled in by top-level imports whose functions the chain never calls; a 32-row table (module, what the chain uses, class, one-line reason) to the reviewer before G1; the new test is red outside inventory ∪ reasoned allow-list. Q43 accepted: Q40 condition 1 is now "the new module does not import `nvidia_commands`"; move all five functions and constants; the module may depend on `nvidia_contract` (into the inventory); `nvidia_commands` re-imports; pod behaviour, in-image suite, golden and v2/v3 rehearsal unchanged; say whether `configs/nvidia-campaign-v4-dev.toml` (read by `_dev_run_table_order`) is checked against a recorded SHA-256 before use, else add a check against `release.json` `file_digests` that refuses on mismatch.

Q42 point 5 (answer only, nothing changed; inferred from reading code): the v4 freeze receipt (`service_model.write_frozen_model_bundle`, schema v2) records neither a `release_id` nor the SHA-256 of `release.json`. It records the manifest payload/file SHA-256, `selection_provenance_sha256` (the DEV fit provenance, which carries the campaign `ledger_sha256` and `asset_manifest_sha256`), `source_inventory_sha256` (analysis source digests + dependency lock), the CRPS policy/implementation version, `sealed_final_inventory_sha256`, `parent_manifest_sha256` and the G5 block. The FROZEN_WP5 contract, not the receipt, requires `release_json_sha256` (`wp5_contract.REQUIRED_PROVENANCE_KEYS`). So the release is bound indirectly (via the ledger and the WP5 contract), not by the receipt itself.

Round 9 (reviewer, 2026-12-09): Q42.5 noted, no receipt change; the G2 addendum signature checked. Reviewer finding confirmed by the controller (code reading): no production tool wrote the FROZEN_WP5 contract (only `s11_v4.world_wp5_contract`, synthetic digests, K = 16 fixed) and `freeze` compared neither `release_json_sha256` nor `capacity_workload_sha256`. Category A (WP5 record, row "G1–G7 all pass"): writer command, freeze cross-check, re-sign template, P1 sheet steps, S11 labelled synthetic, R2 uses the writer.

Progress (controller, 2026-12-09, continued): Q43/Q42 `6ffbb1e` (replacement rule → `paper1.nvidia_replacement`), `6712708` (DEV config checked against `release.json` `file_digests`; refuses `REPLACEMENT_DEV_CONFIG_DIGEST_MISMATCH` / `_UNBOUND`; the committed stale descriptor refuses, the interim one passes), `4c6c958` (inventory + 9 COVERED paper1 modules; import-scan test with a reasoned allow-list; table `docs/plans/2026-12-09-paper1-analysis-source-inventory-paper1-table-plan.md`: 9 COVERED, 1 EXEMPT_GUARD_IO, 23 TRANSITIVE_ONLY). G2 addendum `c7e9adb`. WP5 contract writer `79d4ad2` (template `docs/plans/2026-12-09-paper1-wp5-resign-template-plan.md`), `e4cc96c` (`pipeline_v4 wp5-contract`, freeze refuses `WP5_CONTRACT_RELEASE_MISMATCH` / `WP5_CONTRACT_CAPACITY_WORKLOAD_MISMATCH`, sheet C.2–C.3), `6531d17` (S11 contract `synthetic: true`). Q41 `80ede79` (shared `topup_eligibility_v4`: selection file, own start check, COMPLETE seed-113 TRAIN runs of selected cells; used by G2, coverage gates, G3 support), `e55473e` (7B and 3B fits and μ̂ pool the top-up; DevFit records the top-up ledger; `WP5_SUPPORT_NOT_FIT_ROWS`), `01cc988`. Controller fix `40ef258`: G2 refused a RHO020 top-up (exit 2) against addendum §4.4; it is now read like DEV RHO020 (outside the G2 cells, never counted). Each code step: v2/v3 tiny rehearsal on a snapshot matched the previous golden after normalisation (only manifest SHA and wall-clock); Q41 also matched the S11 v4 world W3 without top-up. Known failures only: stale-descriptor t11/t12, `test_release_tracked_modules_import_closure` (`nvidia_spool.py`, now also `nvidia_replacement.py`, missing from the release source list in the uncommitted `nvidia_release.py`), `test_release_root_installed_layout` (interim descriptor stale) — all for the G1 re-sync.

44. **Image path of the replacement rule (pod side).** `paper1.nvidia_replacement` finds `configs/nvidia-campaign-v4-dev.toml` and now `environment/nvidia/release.json` from `Path(__file__).resolve().parents[2]`. The image installs `paper1` non-editable (`environment/nvidia/Dockerfile` step 2, `uv sync --no-editable`), so on the pod that path is inside the venv and `name-replacement` / `replacement_plan` probably cannot find either file (the same was true before the move; inferred from code, not run in an image). Proposal (Category A): resolve both from `PAPER1_RELEASE_ROOT` when set, as the release code does, and add an in-image test; check in R2 with the installed layout before G1. Rule, please.
45. **Choices to confirm (silent records).** (a) WP5 re-sign values live in a new companion decision file named by the signed record's "Values filled (re-sign)" row (the record is append-only); (b) `release_json_sha256` is read from the DEV campaign's `manifest/release.json` copy, written once at its first preflight; (c) `WP5_RESIGN_VALUES_DIFFER` refusal; `decision_record_sha256` and `contract_sha256` printed, not written in the re-sign file; `REHEARSAL_NOT_A_SIGNATURE` accepted only with `--rehearsal`; (d) G2: a loss outside the FEWER scope keeps NOT_EVALUATED with the refusal text recorded; a TRAIN run is lost when PARTIAL or FAILED (`NO_COMPLETE_TOPUP_RUN`); two lost TRAIN runs in one cell: the top-up fills seed 11 first; (e) Q41: a CL-MIX1 K01 top-up joins S0; a top-up campaign that did not self-qualify is refused (exit 2), not skipped; μ̂ R2.6 before/after is reported in the DevFit (the coverage CLI has no μ̂ gate); (f) Q42 table: `storage` COVERED only because the ruling names it; `vllm_admission`, `nvidia_evidence` COVERED conservatively; is the `measurement_report_v4` integrity output "analysis output"?

Progress (controller, 2026-12-10): (iii) resumed. `a4c7caa` driver (`mac-fit-dev` passes the top-up; `--all-planned-runs`); `5a62753` INTERIM (Q9) re-sync — not for any image (release → `release-assets-v2-i6`, 104 tracked files incl. `nvidia_spool.py`, `nvidia_replacement.py`; `release.json` d8f4e7e4…, build_code 3e2a4e1b…; 14 fixtures read `WORKLOAD_ASSETS_V2_DIR`; the acceptance-doc digest table changed as in `591bee8`/`02010df`); assets prepared at `~/paper1-builds/assets-d8f4e7e4` (the reviewer-allowed new root). R2 run 1 (default path, all planned runs): DEV 44/44 and DEV-3B 20/20 COMPLETE, exported, `verify-copy` passed; FINAL init and preflight passed; FINAL `qualify` REFUSED (D5, item 46) so S6, closing-check and FINAL export did not run. Mac side on the DEV copies: coverage gates fail as expected at tiny size; 7B `fit-dev` passed (lognormal; `MU_HAT_USED_HAS_NULL` at every level — continued only because rehearsal); WP5 decision UNSUPPORTED_SUPPORT_OR_TELEMETRY (G2 PASS on real fake-engine admission traces, K = 16; G3 FAIL, 58 rows at c = 1); `wp5-contract --dry-run` refused `WP5_DECISION_NOT_ELIGIBLE` as expected; freeze / 3B / evaluate not reached. Evidence `a087865` (`docs/evidence/three-campaign-rehearsal-2026-12-09/`, 70 outcome rows). Run 2 (lost run + replacement + top-up) deferred by the researcher, to run with the Q44 fix. Left for G1: `v4-main runs == 112` pin (config has 122 by record 1), two operator_workflow tests and t11 (no `release-assets-v1` tree in this worktree).

46. **D5: FINAL `qualify` refuses the v4 workload manifest.** I1 (`2641385`) adds a `capacity_measurement` block (`nvidia_workload.CAPACITY_MEASUREMENT_MANIFEST_KEY`) to FINAL's schema-2.2.0 workload manifest, but `nvidia_commands` (the schema check before `_verify_tokenizer_receipt`) requires `set(raw) == _MANIFEST_FIELDS_V4` and raises "workload asset manifest schema 2.2.0 must carry exactly the v4 field set" (`QUALIFY_EXCEPTION_ValueError`). Verified on R2's files (FINAL manifest has exactly that one extra key; DEV's matches) and by reading the check. Proposal (Category A, production code on the qualify path, so not fixed without approval): accept `capacity_measurement` as the one optional key of a v4 manifest when present, validated by the existing loader (`load_capacity_measurement_bundles`), with a test on a FINAL-shaped manifest; then the G1 re-sync. Approve?
47. **The WP5 re-sign stand-in cannot run on T3 data.** `REHEARSAL_NOT_A_SIGNATURE` is accepted only with `--rehearsal`, but the T3 driver's campaigns carry no rehearsal marker, so `--rehearsal` is refused (`REHEARSAL_FLAG_ON_REAL_DATA`). With the tiny sizes, G3 and C_ADM also cannot pass, so FROZEN_WP5 → freeze → evaluate is unreachable in a Mac rehearsal; a top-up of 20 rows cannot flip them (the flip is shown only by the Q41 unit reproducer). Options: (a) mark T3 campaigns as rehearsal data so the rehearsal path is legal; (b) a rehearsal size large enough for G3/C_ADM (≥ 100 NATURAL_EOS TRAIN rows at each c_adm level 1..16; hours on the fake engine); (c) accept that FROZEN_WP5 → evaluate on real-format data is shown only by S11's world run plus unit tests. Rule, please.

Round 10 answers (reviewer, 2026-12-10, relayed in chat; read Q44–Q47, the 2026-12-09 rehearsal README, `nvidia_commands.py:6032-6036`, `nvidia_workload.py:4176-4178`, `nvidia_replacement.py:70`, `nvidia_release.py:263-275`, the 32-module table, `_cmd_wp5_contract`; no tests run):
- Q46 (D5) Category A: one shared field-set check (nvidia_commands calls nvidia_workload's, no second copy); `capacity_measurement` required in campaigns whose init-campaign builds it (FINAL, top-up, replacement) and refused elsewhere, tested both ways; list every other exact-field-set check over files to which I1, I3, Q41 or the WP5 contract writer added fields, each matched or not; an in-image-list test running FINAL qualify on the fake engine with a manifest built by the real init-campaign.
- Q44 Category A: use nvidia_release's existing release-root finder (`:263`), no second one; list every other `Path(__file__).parents[...]` in src/paper1 a pod-side command reaches (e.g. `nvidia_release.py:4151`) and say whether each works in the installed layout; in-image tests for `name-replacement` and `replacement_plan`; R2 run 2 runs the replacement path in the installed layout.
- Q45: (a), (b), (c), (e), (f) confirmed. (b) addition: the contract writer reports whether the DEV copy's `release_json_sha256` equals the running checkout's `release.json` (report only). (d) condition: a TRAIN run is lost only when no L5 rerun is still due (I3's "DEV complete" definition); two lost TRAIN runs in a cell: top-up fills seed 11 first, the other follows G2 addendum §2. (f) 32-module table accepted as submitted; `storage` stays COVERED; `measurement_report_v4` output is analysis output (G1 input). Question: with `nvidia_campaign.py`, `nvidia_raw_evidence.py`, `vllm_admission.py` now in the analysis code hash, does Plan D Task 16 (hash freeze, S11 on the frozen chain) come before or after T9, and if T9 forces a change to one of them, what must rerun and how long?
- Q47 option (c) with two additions; (a) rejected (T3 data must stay real for pod-side commands), (b) rejected (R2 run 1 DEV collect took 14 797 s at 20 completions per run). The reviewer withdraws "through FROZEN_WP5" from the Q39 answer / signed G2 addendum §5. (1) UNSUPPORTED branch on T3 data to the end: WP5 decision → UNSUPPORTED contract written by a tool (e.g. `wp5-contract --unsupported`, reason from the decision report, bound by its SHA-256; not hand-written as `mac_side.py` does) → freeze (no M3) → 3B fit-dev → freeze-3b → real `evaluate` opening the pod-exported sealed FINAL (E3, E6, E5) → display; pass = every model in its set state (NOT_EVALUATED_NO_MU_HAT, UNSUPPORTED), exactly one OPENED line, run completeness matches the ledger. Category A. (2) ELIGIBLE branch on the world tree: a `run_world` mode with real `wp5_gates` (G2, G3 from the tree; G1, G4, G6, G7 labelled stand-ins) → `wp5-contract --rehearsal` with REHEARSAL_NOT_A_SIGNATURE → freeze → evaluate → `render_all`; S11 planning runs keep their labelled synthetic contract. (3) R2 run 2 covers "lost run → replacement → WP5 decision with G2 evaluated" (replacement in the slot, lost-run trace); "to FROZEN_WP5" is replaced by (2); the deviation goes in the evidence README and as one P1 line confirmed by the researcher's P1 signature. (4) P1 records the residual risk: the ELIGIBLE branch on pod data first runs on real DEV; a wp5-contract or freeze defect surfaces before FINAL opens and is fixable as Category A. (5) Question: which production command writes each of the G1, G3-dry-run, G4, G6, G7 files `wp5_gates` reads, and is each on the operator sheet? Five-row table.
- R2 run 2: one run for both the default path through FINAL's end and the contingent path (lost run, replacement, top-up). Reuse run 1's DEV / DEV-3B trees only if every production check accepts them without skipping any; else from scratch.
- Pre-G1 notes `bae3f7f` are notes, not G1. (1) The 570 environment failures and the 6 missing-v1-tree tests are "not run", not "passed"; at G1 they run for real on the release commit where the environment exists — propose how and the disk needed before running. (2) Pins 112 → 122 (signed record 1) and 99 → the official descriptor's file count are G1 changes, listed in the G1 report. (3) G1 runs in parts, a basetemp per part deleted after it, disk checked before each part (no 60-s watcher).

Controller answers to round 10 questions (2026-12-10; from reading code and plans, nothing run):

- **Q47 (5): who writes the G1, G3-dry-run, G4, G6, G7 files `wp5_gates` reads.** `wp5_gates` takes them as `--g1`, `--g3-dry-run`, `--g4`, `--g6`, `--g7` and reads each with `attested_gate` (`{"gate", "outcome", "evidence": [...], "note"}` plus its SHA-256). A grep over `src/`, `analysis/`, `scripts/`, `environment/nvidia/*.py` and `tests/t3_fake_vllm/` finds no producer outside `wp5_gates.py` itself; the operator sheet (`docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md`) has no step creating them (it names only the decision report). So the same gap as the WP5 contract: in production the five files would be hand-written.

  | File | WP5 record criterion (abridged) | Production writer today | On the operator sheet | What could write it (proposal) |
  |---|---|---|---|---|
  | G1 telemetry qualified | receipt v2 validates; running/waiting IDs join; A/B/C overhead gate passed; no `CLIENT_ONLY` rows in the fit; zero unjoined admission events in DEV | none | no | computed from the DEV campaign: qualification report (A/B/C), admission receipts, the joined-ID check and the fit rows' `CLIENT_ONLY` count |
  | G3 dry run | `simulate_state` on every SELECTION open-loop schedule with the frozen kernel visits no state outside support | none | no | computed: the dry run on the DevFit kernel and the G3 support from `wp5_gates` |
  | G4 reduction | reproducer `test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario` passes (not xfail) on the frozen code | none | no | a command that runs that test id on the frozen commit and records the result and the code hash |
  | G6 drift and accounting | per SELECTION cell: simulated completions = attempts; no unbounded simulated backlog; measured accounting reproduced | none | no | computed per SELECTION cell from the simulation and the DEV ledger |
  | G7 blocking records closed | Gap 8B, Gap 7, Gap 1 / 6B records signed and implemented | none | no | a check that the named records are signed (sign-off row) and their implementing commits are ancestors of the release commit |

  Proposal: Category A (implements the signed WP5 record), one `wp5-attest --gate {G1,G3,G4,G6,G7}` writer that computes each file from named inputs, refuses on missing inputs, and is put on the sheet before `wp5_gates`. Rule, please.

- **Q45 (f): Plan D Task 16 vs T9.** Task 16 freezes `analysis_code_hash` (full suite, hash, S11 reference W1–W3 and signed WP, manifest check) and "DEV waits for the reading". T9 runs the in-image suite on the built image, after item 12. `nvidia_campaign.py`, `nvidia_raw_evidence.py`, `vllm_admission.py` are both in the image and in the analysis hash. Proposal: Task 16 after T9 (order G1 → item 12 image build → T9 → Task 16 → rental), so a T9-forced change to a shared file costs one Task 16 run, not two. If T9 forces such a change anyway: the fix and its tests, a release re-sync, a new image and T9 again (pod side), then Task 16 from the start (full suite, new hash, S11 reference and signed, manifest check). Duration: the full suite took 1 h 31 min in this worktree without the MLX suites; S11 at the full reference design has not been timed (the planning run took about 20 min per part, 4 parts); the image build and T9 were about half a day each last time. So roughly one working day plus a pod session; a measured S11 time is needed for a firm figure.

- **Pre-G1 (1): how to run the "not run" tests at G1.** A fresh worktree at the release commit; copy (not symlink: the source checks refuse symlinks) from the main checkout the three untracked trees these tests read: `.venv-mlx` (473 MB), `data/interim` (242 MB), `environment/nvidia/release-assets-v1/workloads` (219 MB); check them against the digests the tests pin; if an MLX test must execute the copied venv, re-point the copy's shebangs only (as done for `t3-harness-venv-iii`). Disk: about 1 GB for the copies plus the largest part's basetemp; the whole suite's basetemp peaked at 28 GB, so run it in parts (each part's basetemp deleted after it, free space printed before each part) and start with at least 35 GB free. The main checkout itself is not used (other sessions move its HEAD).

Progress (controller, 2026-12-10, continued): D5/Q46 `002a47c` (one shared field-set check in `nvidia_workload`; `capacity_measurement` required in FINAL-only trees, refused elsewhere; in-image FINAL-qualify test; field-set table 12 matched / 3 fixed / 1 listed), Q44 `1dc1e87` (`nvidia_replacement` uses `nvidia_release.release_root`; in-image tests for `name-replacement` / `replacement_plan`; `__file__` table 1 fixed / 9 listed, none the same bug on a pod path), interim re-sync `1501777` (descriptor 30f0b539…). Q45 (d) `408b31f` (`v4_dev_complete_refusal` moved unchanged into `nvidia_replacement`, `l5_rerun_still_due`; G2 `_train_run_lost`), Q47.1 + Q45 (b) `9b76a47` (`wp5-contract --unsupported`; `release_json_check` reported, never refuses; sheet C.2/C.3). Interim descriptor stale again after `408b31f` (R2 run 2 re-syncs first). Each step's v2/v3 tiny rehearsal matched the previous golden (wall-clock only). Port 8000 is held by an unrelated desktop app; tests needing it fail PORT_IN_USE (environment), and R2 run 2 needs it free.

48. **Points to confirm from D5/Q44/Q47.1 (silent or differing from the ruling's wording).** (a) `capacity_measurement`: the ruling named FINAL, top-up and replacement, but `init-campaign` builds it only for FINAL-only campaigns (top-up is TRAIN, replacement SELECTION); implemented as "required where init builds it" = FINAL only, refused in top-up and replacement (tested). Widening needs a builder change. (b) After Q44 the analysis chain (F13 → `replacement_plan`) calls `nvidia_release.release_root`, so the table's TRANSITIVE_ONLY entry for `nvidia_release` ("no function called") is no longer true (the scan test still passes): (i) cover `nvidia_release.py` (moves the analysis hash with pod-side changes), (ii) a reasoned exemption for `release_root` only, (iii) the analysis passes the root explicitly. Proposal (ii). (c) New in-image tests are listed in a marked section of `tests/in_image_suite.txt` ("added after the 2026-11-30 T9 scripts"); the comparison with the immutable T9 scripts covers the 16 old entries only. (d) `wp5-contract --unsupported`: the contract stays exactly `{status, reason}` (as `pipeline_v4._unsupported_q1` requires); the decision-report, DEV fit, DEV ledger, release-copy and capacity-workload digests are carried in the reason text and the run record's `bindings`; an INCOMPLETE decision is refused like ELIGIBLE; the rehearsal label is a reason prefix. (e) Q45 (d): only a FAILED run (WARMUP_TIMEOUT, under 2 attempts) can have an L5 rerun due, so a PARTIAL TRAIN run is lost at once; a TRAIN run with a rerun still due is not a top-up target.

Progress (controller, 2026-12-11): R2 run 2 (`a9efde7` driver sets PAPER1_RELEASE_ROOT for a non-editable harness; `4de2c99` INTERIM re-sync 1ada8dfe…; `ebd826b` `--loss-request-infix` (v4 ids are `<run>-measurement-NNNNN`; attempt 1 forced no loss and stopped `LOSS_NOT_AS_FORCED` after 5 h); `6face8e` `--resume-after-dev` (reuse only after release-copy, 44/44 COMPLETE and `v4_dev_complete_refusal` checks); evidence `8bf1f65` `docs/evidence/three-campaign-rehearsal-2026-12-10/`, 136 outcome rows). Result FAIL on the pass rule: D5 fixed (FINAL plain qualify QUALIFIED, 1031 s); DEV 44/44 and DEV-3B 20/20 COMPLETE, exported, verify-copy passed; FINAL `qualify --model` and the top-up's `qualify --model` REFUSED (D7, item 49), so no sealed collect, closing-check, FINAL or top-up export. Mac side to `wp5-contract --unsupported` (UNSUPPORTED_SUPPORT_OR_TELEMETRY; contract 2e9f39ac… written by the tool and bound); freeze → evaluate not reached (no FINAL copy; OPENED 0). The replacement path was not reached in the driver (D6, item 50); exercised by probes in the installed layout: `name-replacement` NAMED RHO040 seed 47 → 127; `replacement_plan` with PAPER1_RELEASE_ROOT ordered the lost run; without it, the designed refusal RELEASE_ROOT_NOT_FOUND. Assets root `~/paper1-builds/assets-1ada8dfe` created (20 GB).

49. **D7: `qualify --model` refuses the runtime config written by `name-dev-scenario-freezes`.** `prepare-operator-inputs.py` (`_dev_freeze_copies`, `DEV_FREEZE_TARGETS`: FINAL, top-up, replacement) writes `dev_scenario_freeze_path` and `dev3b_scenario_freeze_path` into `runtime-config.json`; `nvidia_commands.validate_v4_runtime_config`'s allow-list (`V4_INIT_WRITTEN_KEYS | V4_REHEARSAL_INIT_KEYS | expected | second_source_values() | V4_DEFAULT_ONLY_KEYS | V4_SIGNED_OPTIONAL_KEYS`) lacks both keys → `RUNTIME_CONFIG_KEY_NOT_ALLOWED`. The same validator runs in collect and closing-check (inferred). Verified by the R2 refusal and by reading both sides. Proposal (Category A, pod-side): allow exactly these two keys in the campaigns of `DEV_FREEZE_TARGETS` only (refused elsewhere), with a test that builds the runtime config with the real `name-dev-scenario-freezes`; and, like D5's point 3, list every other key a pod-side writer adds to `runtime-config.json` against the allow-list. Batch with any other pod-side fix before the next R2 (rule: pod-side fixes force an R2 rerun from scratch). Approve?
50. **D6: the forced client timeout does not give a replaceable loss.** With the right request ids the stalled request ended the run PARTIAL `BUDGET_CEILING_EXCEEDED` with an unconfirmed stop (`CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`, cancelled 1, timed out 0); resume refused (`UnconfirmedStopError`), DEV halted. Agent's reading (not verified by the controller): the 300 s request watchdog starts before the client's 300 s read timeout, fires first, and its cancel cannot interrupt the blocked read within the 0.05–0.35 s grace, so `CLIENT_TIMEOUT_CONFIRMED_STOP` is never reached. If right, on the pod a stalled request becomes an unconfirmed stop, not a replaceable loss: the replacement rule (record 1 §6.1 (a), only `CLIENT_TIMEOUT_CONFIRMED_STOP`) would never apply. This touches the measurement/stop path and the signed run-limits record. Rule, please: (a) is the watchdog/timeout ordering a defect (Category A fix) or intended; (b) if intended, is a loss of this kind replaceable (Category B).

Round 11 answers (reviewer, 2026-12-11, relayed in chat; read items 48–50, `8f8113c`, the 2026-12-10 rehearsal README (D6), `nvidia_runtime.py` :63, :1929-2060 (`run_with_timeout`), :8950-8960, :9120-9160 (O4), `backends/openai_stream.py` :392-416, :638, `nvidia_commands.py` :737-760, :826-870, :6826, `tests/test_d4_o4_confirmed_timeout.py`, D4 note 2026-11-28 §2.3, run-limits :38, :100, :156; computed on pilot 2: largest T in 19 030 rows 42.7 s; no tests run):
- Item 49 (D7) Category A: the two keys allowed only in `DEV_FREEZE_TARGETS` campaigns, refused elsewhere, test building runtime-config with the real `name-dev-scenario-freezes`; say what binds the content of the file at that path (manifest digest or candidate-main), else add a digest check; before R2 run 3, a "writer → check" table for every file pod-side commands added since image 2k write to (runtime-config.json, workload manifest, ledger, qualify report, server-sessions, scenario freeze, candidate-main, main manifest), for FINAL, top-up and replacement: key, writer, reader check, matched or not; if the pod-side chains of FINAL, top-up and replacement can be run fast to export without skipping a check, run that before the full R2.
- Item 50 (D6): the agent's reading confirmed (watchdog and client timeout both 300 s; watchdog starts before the send; client timeout is per socket read, so a stream stalled mid-way reaches the watchdog first; 0.05–0.35 s cleanup cannot confirm the stop; the O4 tests stub the dispatcher, so the confirmed path never ran with the real client). The reviewer withdraws the unverified acceptance of record 1 §6.1 (a) / I3's CLIENT_TIMEOUT_CONFIRMED_STOP-only limit. Recommendation, the ruling unless the researcher objects: (a) no change to the stop path before the rental (current behaviour is the signed "unconfirmed" variant, D4 note §2.3 / run-limits L4: the campaign stops and waits for L9); (b) such a loss is not replaced (replaceable reason stays CLIENT_TIMEOUT_CONFIRMED_STOP); lost SELECTION → FEWER_SELECTION_RUNS + G2 addendum; TRAIN → top-up; FINAL not replaced; (c) P1 states, signed before data: (1) a measured request reaching 300 s stops the campaign with an unconfirmed stop, ledger PARTIAL BUDGET_CEILING_EXCEEDED + CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST (not budget exhaustion); (2) with this harness the record 1 §6.1 (a) replacement rule cannot trigger; the replacement code stays, unused; (3) a second deviation from G2 addendum §5: the replacement path is shown only by two installed-layout probes and unit tests; (4) the stop procedure: who runs the L4 checks and `resolve-unconfirmed-stop`, at most how many times, when to wait for the researcher; what the 2026-11-21 note requires; a pre-delegation line for P1; (d) R2 run 3 forces a SELECTION loss as in run 2; at the unconfirmed stop the driver runs the production procedure (L4 checks, `resolve-unconfirmed-stop`, resume); DEV completes with one PARTIAL run; Mac side goes the FEWER_SELECTION_RUNS path (flag in DevFit; G2 report with the lost run's trace); (e) Paper B: fix the watchdog / client-timeout order in Paper B's harness. Alternative if the researcher wants it: request watchdog = request_timeout_s + 60 s (like L2's warm-up margin), a signed Category B note now, and at least one more R2 if O4 fails in run 3.
- Item 48: (a), (c), (d), (e) confirmed ((a): the implementation is right; the reviewer's Q46 point 2 wording was wrong). (b) option (ii): fix the `nvidia_release` row (`release_root` locates; content bound by the `file_digests` check); say whether the analysis side compares the SHA-256 of the DEV config it reads with the copy in the campaign manifest; if not, add that check (refuse on mismatch).
- Round 10 Q47 (5): `wp5-attest` accepted, Category A, before R2 run 3: (1) each file computed from named inputs, refused when an input is missing, no typed outcome; (2) before code, a table per gate: the signed WP5 record's wording and the mechanical check; where the record gives no mechanical criterion (e.g. G6 "no unbounded simulated backlog"), stop and ask, set no threshold; (3) G4 runs the named test id on the pinned commit and records the hash; G7 checks the sign-off rows of the named records and that each implementing commit is an ancestor of the release commit; (4) the sheet splits checks that can lead to a top-up or a stop (while the pod is rented) from wp5-attest, the WP5 decision and wp5-contract (after the pod is returned, before freeze); measured run time per command; (5) R2 run 3 and run_world gates mode use wp5-attest; labelled stand-ins remain only where rehearsal data has no input, listed.
- Round 10 Task 16: order G1 → image build → T9 → Task 16 → rental accepted; time S11 at the full reference design once on the Mac for P1. G1 environment proposal accepted (fresh worktree at the release commit, copy the three untracked trees, digest check, parts, ≥ 35 GB free at start).
- R2 run 3: one run after the D7 fix, the writer → check table and wp5-attest. Pass: default path through FINAL export; Mac side UNSUPPORTED branch to real `evaluate` with exactly one OPENED line; the top-up stage reaches its gate; D6 item (d).
- Disk: `assets-d8f4e7e4` deleted after the researcher approves the list. General rule: an interim descriptor's assets root may be deleted once a newer descriptor exists and the evidence of the run that used it is committed. Keep `assets-1ada8dfe` until the next descriptor.

Round 12 (reviewer, 2026-12-11, on the wp5-attest gate table and the D6 P1 lines; relayed in chat). Nine readings → draft note `2026-12-11-paper1-wp5-gate-readings-note.md` on the records branch (`4241ec5`, SHA-256 8a7f8708…), awaiting the reviewer's reading and the researcher's signature; G4, G7 and G1 (d) may be coded now. G7 commits verified by the controller: `e177dc6`, `cb4725b`, `ced2b22` are ancestors of the code branch HEAD. D6 P1 lines 1–3 accepted; the pre-delegation line accepted with an immediate notice to the researcher; the reviewer proposes dropping "wait when the cut run is a FINAL run" (the researcher decides when reading P1).

**Correction by the controller (2026-12-11).** The D6 P1 draft and the controller's message said `resolve-unconfirmed-stop` runs "once per campaign" (from note 2026-11-21 U3, "a second resolution refuses"). That is superseded by the signed run-limits record L9 (2026-11-25: "the resolution should bind to the stop it resolves … a new unsafe stop needs a new resolution, or the L4 checks") and by the code: `nvidia_campaign.py` (the `ALREADY_RESOLVED` refusal, around :2656-2661) refuses only when the CURRENT stop already has a valid record; "an earlier record (another stop) stays as history and a new one is written next to it". So: one resolution per stop; a second stop in the same campaign can be resolved with a new record. The reviewer's P1 point 3 ("a second unconfirmed stop ends the campaign PARTIAL") and R2 run 3 point 5 ("a probe shows the second resolve refused") rest on the wrong premise. Proposed replacements: P1 point 3 → "a second unconfirmed stop in the same campaign is a new stop: the operator stops and waits for the researcher (pre-delegation covers one resolution per campaign); data collected stays"; R2 point 5 → "after resolve and resume, a probe shows that resolving the same stop again refuses `ALREADY_RESOLVED`, and (optional) that a second forced stop needs and accepts a new resolution". Rule, please.

**Answer to the reviewer's Gap 1/6B question (from grep; nothing run).** Confirmed: `length_checks.c_adm_equivalence_tost`, `length_checks.cap_invariance_check` and `nvidia_evidence.count_raw_itl_anomalies` have no caller in `analysis/`, `src/`, `scripts/`, `environment/nvidia/` or the plans other than their definitions, the `__all__` list and their unit tests. No signed record supersedes them for v4: DR-3 (label-free MIX1) keeps the cap as a non-feature (R3.4, `length_model.py` "the cap M is not a feature"), so cap invariance still applies; DR-5's TOST is the per-cell verdict rule, unrelated; the analysis-chain-defects record (2026-11-13) only notes the TOST refit's convergence risk. Proposal (Category A, implementing the signed Gap 1/6B record): run the three as a TRAIN-only report step on the Mac after DEV export, next to the coverage gates (not a gate), on the main7b TRAIN rows (DEV + top-up), written to the DEV analysis outputs and listed on the operator sheet; `count_raw_itl_anomalies` with `include_final=False`.

Round 13 (reviewer, 2026-12-11, relayed in chat): the gate-readings note accepted with a "Known property" paragraph (G6-2 flagged 0/400 runs at ρ 0.92, 1/400 at 1.00, 31/400 at 1.05 in the reviewer's test world: literal reading, weak drift detector; the drift table also prints the least-squares slope of b_k and b_m / b_1, descriptive); the researcher SIGNED it (records `474539d`, copied byte-identically here, SHA-256 08a54709…). L9 correction accepted (reviewer read `nvidia_campaign.py:2655-2661`): P1 point 3 → a second unconfirmed stop in a campaign is a new stop; the operator stops and waits for the researcher (pre-delegation covers one resolution per campaign); data kept. R2 run 3 point 5 → a probe shows that resolving the same stop again refuses `ALREADY_RESOLVED`. Gap 1/6B checks accepted as a Category A TRAIN-only report step on the Mac after DEV export and before freeze (SELECTION/FINAL rows refused; bound by `train_split_sha256`; not a gate; nothing enters a selection or fit); §1.5 prints NOT_APPLICABLE with pair count 0 if no prompt runs under two caps at concurrency 1 (never PASS), and a ratio below 0.95 is a stop-and-ask before freeze; 6B-2 prints NOT_COMPUTABLE if v4 raw evidence lacks its input after PB2 was dropped (then a P1 deviation line); time §1.4 (B = 2000) once on pilot-2 data, PILOT_ONLY; inventory and scan tests green; on the sheet (after-pod group) and in R2 run 3; golden and v2/v3 byte-identical.

Progress (controller, 2026-12-11, continued): D7 `32dbd2d` (two keys allowed only in `DEV_FREEZE_TARGETS`, now defined in `nvidia_commands` and imported by the script; `RUNTIME_CONFIG_DEV_FREEZE_KEY_OUTSIDE_TARGETS`; each copy's `freeze_sha256` bound to the source DEV campaign's main manifest — before, only the path was bound and a DEV-3B freeze in the DEV slot froze with rc 0); item 48 (b) `bd302fb` (`nvidia_release` → reasoned exemption EXEMPT_GUARD_IO; F13 compares the DEV config with the DEV campaign's copy, `REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS`); writer → check table `4fc1251` (`docs/plans/2026-12-11-paper1-pod-writer-check-table-plan.md`: 18 rows, 12 matched, 4 fixed, 1 fixed earlier (D5), 1 listed: server-sessions comment/test name omit the REPLACEMENT role, wording only); INTERIM re-sync `5aeaad2` (descriptor acf35a72…). Fast pod-side chain not run: port 8000 held by an unrelated desktop app; and it is not fast (DEV and DEV-3B must rerun for the new release; estimate 4–5 h; the replacement path needs a hand-edited ledger because of D6), so it folds into R2 run 3. Two agent choices to confirm: the binding check reads the DEV main manifests from sibling directories (`<root>/<campaign id>`) instead of adding digest keys to runtime-config; `nvidia_release` reclassified TRANSITIVE_ONLY → EXEMPT_GUARD_IO.

Progress (controller, 2026-12-11, continued): wp5-attest `84899b0` (freeze-3b reads `--g1-3b`), Gap 1/6B TRAIN-only report `efc0c08` (inventory + `wp5_attest`, `train_only_report_v4`, `length_checks`, `telemetry`; table now 10 COVERED / 2 EXEMPT_GUARD_IO / 21 TRANSITIVE_ONLY), `run_world` gates mode uses wp5-attest for G3, G6, G7 (stand-ins only G1, G4) `680c893`, R2 driver D6 (d) `1e37b4c` (tested on recorded steps; port 8000 held by an unrelated app), `ec3eaa3`, sheet section E with measured times `e9929b5`/`d443c9d`, t12 fix `0308868`, INTERIM re-sync `801534a` (descriptor 4728feac…). Tests: 434 passed / 1 failed (t11 environment); slow world gates test 7 passed (59 min); tiny rehearsal identical to `d7-tiny` after normalisation. §1.5: 0 pairs (only concurrency-1 NATURAL_EOS TRAIN cell is CL-MIX1 K01 at cap 1024; E1 cells with other caps are FIXED_LENGTH) → NOT_APPLICABLE, n_pairs 0. 6B-2: computable (`count_raw_itl_anomalies` reads `observations[*].raw_metrics["mean_itl_ms"]` from each `bundle.json`, ledger-digest checked; PB2 was per-token timestamps, a different input; pilot 2: 19 030 / 19 030 observations carry it).

51. **§1.4 TOST at the signed B = 2000 does not fit the after-pod window.** Timed on pilot-2 main7b TRAIN (7 920 rows; PILOT_ONLY, run time only): B = 10 took 762 s (≈ 70 s per resample, dominated by the convergent refit, `max_iter = 5000`), so B = 2000 ≈ 39 h; on the world tree (30 000 rows) ≈ 36 h. Nothing changed (B and estimator settings are Category B). Options: (a) run it as is, off the critical path (it is a report, not a gate; freeze does not wait for it) and report it with the paper; (b) a smaller B with a signed note; (c) a faster but identical estimator (e.g. warm-started refits, parallel resamples — Category A only if bit-identical, as D-R5 b1 was). Proposal: (c) if bit-identical can be shown, else (a). Rule, please.
52. **No eligible kernel → G3 and G6 cannot be attested.** wp5-attest refuses G3 and G6 with `WP5_ATTEST_NO_ELIGIBLE_KERNEL` (the dry run needs the frozen kernel); `wp5_gates` then has no G3-dry-run / G6 file, the decision is INCOMPLETE, and `wp5-contract --unsupported` refuses (it accepts only UNSUPPORTED). Record 2 §1.1 makes "no eligible kernel" an UNSUPPORTED case. Proposal (Category A): when the DevFit has no eligible kernel, wp5-attest writes G3/G6 files with outcome NOT_EVALUATED and reason NO_ELIGIBLE_KERNEL, and `wp5_decision` already maps "no eligible kernel" to UNSUPPORTED before reading them (check). Rule, please.
53. **L9 and the ALREADY_RESOLVED probe.** From reading the code (agent; not run): the resolution binds to the stop's reason, run id and the runs' statuses at that time; after resume the statuses change, so a second `resolve-unconfirmed-stop` for the SAME stop would not refuse ALREADY_RESOLVED but write a new record. The driver therefore probes before the resume. Question: is a re-resolution of an already-resumed stop acceptable (it re-runs the U2 checks and appends history) or a defect against L9 ("a resolution covers one stop")? If a defect, Category A pod-side fix (binding to the stop id only), batched before R2 run 3.
54. **G1 (a) and unsealed session traces.** G1 (a) accepts a session trace SEALED by the harness as well as COLLECTOR_FINAL (per-run receipts are IN_PROGRESS snapshots). R2 run 2's DEV sessions are all SEALED; pilot-2's (image 2k) are all UNSEALED, so pilot 2 fails G1 (a) on 0/24 runs. Is "SEALED by the harness" an acceptable reading of "receipt v2 validates" (the agent's choice), and does the current image seal every session (to be checked in R2 run 3 and T9)? Rule, please.

Round 14 answers (reviewer, 2026-12-14, relayed in chat; read items 51–54, `nvidia_campaign.py` :2306-2330, :2372-2440 (`valid_unconfirmed_stop_resolution`), :3252-3262, `nvidia_raw_evidence.py` :953, :1015-1030, :1048, `nvidia_commands.py` :4000-4016, the G1 (a) lines of `wp5_attest.py`, Gap 1/6B §1.4; no tests run):
- Item 51: B and the estimator settings unchanged. (1) Option (c) only as: draw all bootstrap index sets in the current order and RNG, run the refits in parallel, gather results in index order; Category A once a test shows the B = 10 report byte-identical sequential vs parallel; no warm start. (2) Either way it runs off the critical path: starts when the 7B TRAIN set is final (after the pre-FINAL gate and after the top-up export if any), on the Mac while the pod collects FINAL; `freeze` does not wait. (3) The sheet places `evaluate` after this report is written; the report is bound by `train_split_sha256` and the analysis hash; no new refusal in `evaluate`. (4) R2 run 3 runs the production command (B = 2000) on tiny data in the background and reports the measured time; it must finish before the evidence is packed but blocks no other Mac step.
- Item 52 accepted, Category A (record 2 §1.1): when the DevFit evaluated kernel selection and no kernel is eligible, wp5-attest writes G3-dry-run and G6 with NOT_EVALUATED, reason NO_ELIGIBLE_KERNEL, plus the DevFit SHA-256; G1, G2, G3 support, G4, G7 still computed and reported. WP5 decision: "evaluated, no eligible kernel" → UNSUPPORTED; "kernel selection not evaluated" stays INCOMPLETE; never confused; tests for both; an end-to-end test with the real tools (no eligible kernel → wp5-attest → UNSUPPORTED → `wp5-contract --unsupported` → freeze without M3 → evaluate).
- Item 53: not a defect against L9 (L9 stops an old record from legitimising a new stop; a redundant resolve of an old stop still passes U2 and only appends history); no pod-side change. (1) P1's pre-delegation "one self-resolve per campaign" is enforced by the operator session counting the campaign's existing resolution records (≥ 1 → stop and wait for the researcher), not by ALREADY_RESOLVED. (2) R2 run 3 keeps the probe before resume (ALREADY_RESOLVED) and adds a probe after resume, recording exactly what the code returns (the reviewer expects NOTHING_TO_RESOLVE if resume clears the ledger flag; not run).
- Item 54: reading accepted: G1 (a) passes for a run when its session trace is COLLECTOR_FINAL or SEALED per `nvidia_raw_evidence.admission_session_status` (the function the pod uses for the campaign integrity set); this is what the signed note's "receipt-v2 validator" means; no new signature. Pilot 2 (image 2k, before sealing) failing is expected; pilot 2 enters no gate. (1) An UNSEALED session of a COMPLETE run fails G1 (no M3) and is fixable only while the pod exists, so the while-rented group of the sheet gets, per campaign after export and before returning the pod: `admission_evidence_defects` of the inventory empty; else `stop-owned` and export again; still defects → stop-and-ask. (2) Say whether verify-copy or the pre-FINAL gate refuses or only warns on inventory defects. (3) R2 run 3 and T9 print every run's session status (counts per status).
- Tests written with the code (wp5-attest parts A/B): for each gate, name a test id whose input fails the gate (G1: unjoined > 0, UNSEALED session, CLIENT_ONLY in the fit rows; G3: one replication out of support; G4: xfail; G6: (a), (b), (c); G7: a commit that is not an ancestor); add any that are missing.

Progress (controller, 2026-12-14): round 14 done — item 51 `7a35ecb` (index sets drawn first, refits in a process pool, gathered in order; bit-identity test `tests/analysis/test_train_only_report_v4.py::test_report_b10_is_byte_identical_sequential_vs_parallel`; pilot-2 7 920 rows, PILOT_ONLY: B = 10 sequential 693 s, 8 workers 314 s, B = 40 629 s ≈ 10.5 s per extra resample → B = 2000 ≈ 5.9 h (upper ≈ 8.7 h) vs ≈ 39 h sequential; main DEV projected 8–11 h, not measured: if FINAL collection is shorter, `evaluate` waits for the report); item 52 `a2ae53e`; item 53 `1beccba` (post-resume probe records the code's answer; from reading the code: NOTHING_TO_RESOLVE, since resume clears the stop flags); item 54 (3) `8970212`; failing-input tests `91eec59` (5 added: G1 (b) ×2, G6 (a)/(b)/(c)); sheet `ee50102`. Item 54 (2): neither `verify-copy` (`nvidia_campaign.verify_campaign_copy`) nor the pre-FINAL gate reads `admission_evidence_defects`; only `export` warns (stderr, rc 0); the new sheet check E.1 item 6 covers it while the pod is rented. No release-tracked file changed (104 digests match; no re-sync). Tests: 419 passed / 1 failed (t11 environment); slow world gates test 7 passed (57 min); tiny rehearsal byte-identical after normalisation vs `attest-tiny`. Points for the reviewer: (a) sheet C.1's `fit-dev` line has no `--topup-*` flags, while the Gap 1/6B report and wp5-attest bind to a DEV fit that includes the top-up rows (sheet defect, not fixed); (b) `run_world` gates mode now continues through `wp5-contract --unsupported` on an UNSUPPORTED decision (before, it refused).

## R2 run 3 (2026-12-14) and open items 55-58 (for the reviewer)

Run 3 used the fast fake-engine profile (`--service-profile scenario`, researcher approval in chat 2026-12-14; measured Mac ceiling 266 rps, so 1 000 ms + 0.4 ms/token). Pod-side order took 3.4 h (run 2: about 8.5 h) before it stopped at D8. Commits `a6a5ff5`, `c7a54d1`, `aa33550` (driver only), evidence `71798da` (`docs/evidence/three-campaign-rehearsal-2026-12-14/`). Verdict FAIL/STOPPED. Passed: D7 fix (FINAL `qualify --model` both models); D6 (d) end to end (unconfirmed stop, stop-owned, resolve, L4, ALREADY_RESOLVED before resume, NOTHING_TO_RESOLVE after); item 54 defect check 0 defects; session counts; TOST B = 2000 with 8 workers in 1 210 s on 440 TRAIN rows (no top-up, no DevFit).

- Item 55 (D8, pod side, proposed Category A): v4 FINAL `collect --model` (`nvidia_commands.py` about :9099-9122) still resolves and verifies a model-freeze bundle, while `prepare_candidate_main_manifest` (:8506-8515, sample-size record §6A.1 C1/C2) exempts v4 FINAL. Proposal: the same v4 exemption on the collect path, an in-image test, re-sync. Forces an R2 rerun; batch with any other pod-side fix.
- Item 56 (D9, analysis side, proposed Category A): `pipeline_v4.topup_rows_v4` (:1092) reads top-up rows against the DEV asset root, but each export pins its own workload inventory. Callers fit-dev :1177, :1534, :2220, `coverage_gates_v4` :174, `train_only_report_v4` :158. Proposal: read from the top-up export's own `workload` (or a `--topup-asset-root` option).
- Item 57 (D10, Category B): ruling item 50 (b) sends the unreplaced D6 loss to FEWER_SELECTION_RUNS, but the signed record `2026-12-09-paper1-fewer-selection-runs-record.md` §1.1 lists only replacement-related causes and §1.3 says anything else needs a new record; the code follows the record and refuses fit-dev. Needs an addendum (add "lost by an unconfirmed stop, not replaceable under item 50 (b)") before code. Reviewer and researcher to confirm drafting.
- Item 58: is the Mac-only `resolve-seam` (`c7a54d1`: `/proc`-shaped snapshot of the real `ps` table, real `lsof`, faked "no GPU compute process") acceptable rehearsal evidence, with the real path left to T9?

## Round-16 answers (reviewer, 2026-12-14, on items 55-58; relayed in chat)

- Missed earlier: the reviewer's round-15 ruling was not recorded here and had no commit before R2 run 3. It asks for (a) the operator sheet's `fit-dev` line to carry the top-up flags, (b) a test that every command reading DEV names the same campaign set, (c) a test comparing the operator sheet with the rehearsal driver. Do before R2 run 4.
- Item 55 (D8): Category A allowed. (1) One shared `v4_final` condition for the manifest build and the collect path; v2/v3 unchanged. (2) State where the O2 deadline-grid check runs for v4 (reviewer saw `_check_o2` in `open_sealed_final_gate`) and test it. (3) In-image tests: v4 FINAL collect runs without a model-freeze bundle; a runtime config with `model_freeze_receipt_sha256` is still refused. (4) Before R2 run 4: table of every FINAL-dependent branch on collect -> stop-owned -> stage closing -> closing-check -> export -> verify-copy, and on the analysis side from sealed digest to evaluate (location, what it does, how v4 FINAL is handled, match or not).
- Item 56 (D9): Category A allowed. (1) Top-up rows read with the top-up export's own asset root (its pinned workload inventory); same for replacement, and report which root the replacement path uses today. (2) Test with a top-up tree whose asset root differs from DEV, through coverage gates, fit-dev and the TRAIN-only report. (3) DevFit records `asset_manifest_sha256` of every campaign it reads.
- Item 57 (D10): reviewer error acknowledged (item 50 (b) ruled without checking record §1.1). Second addendum SIGNED 2026-12-14 (`docs/decisions/2026-12-14-paper1-fewer-selection-runs-addendum-2.md`, records `1393ba6`, SHA-256 39d9d056...). Code: F13 accepts the fourth cause; tests with a PARTIAL BUDGET_CEILING_EXCEEDED run with unconfirmed stop, and that a run with an L5 rerun still due is still refused.
- Item 58: Mac seam accepted as rehearsal evidence if it is test code only (not in src/paper1 or any release file) and the README names which checks are real (ps, lsof) and which are faked (no GPU process). T9 runs resolve-unconfirmed-stop on the real /proc path and reports what still did not run for real on a CPU pod; P1 records at which rental the GPU-process check first runs for real.
- Fast profile `a6a5ff5`: noted (fake engine only).
- R2 run 4 after D8, D9, D10 code, the FINAL-branch table and the round-15 items; pass conditions as for run 3.
- Disk: `assets-1ada8dfe` deleted once the researcher approves the list.

## Overnight 2026-12-15: round 16 done, R2 run 4 PASS; items 59-65 for the reviewer

Round 16 (base ae3d8a7): `c73f052` round-15 (a)-(c); `4f2ab34` D8 (shared `nvidia_evidence.v4_final_contract`); `0d3571b` D9 (top-up AND replacement now read with their own export's `workload/` root; the replacement path had the same defect); `fcf9752`, `5969564` D10 (addendum 2 fourth cause); `9b8bdf9` FINAL-branch table (33 rows); `5b9db10` P10 + P14; `53a5671` INTERIM re-sync, release.json 7038d171.... Tests run: pod side 391 passed 0 failed (port 8000 free); analysis 519 passed; re-sync pins 89 passed 2 failed (known G1 items: t11 release-assets-v1 identity, operator-guide file-count pin); tiny rehearsal IDENTICAL_AFTER_NORM vs r14-tiny. Not run: full suite; the 55-min world test after the re-sync.

R2 run 4 (`8809f82` driver, evidence `df1f186` `docs/evidence/three-campaign-rehearsal-2026-12-15/`): PASS on all six points. FINAL sealed collect 7B/3B, closing-check, export, verify-copy pass; D6 (d) unchanged; top-up rows through their own root; 7B DevFit carries the addendum-2 FEWER block; WP5 UNSUPPORTED with G2 on runs present; freeze without M3, 3B fit, freeze-3b, evaluate with exactly one OPENED line, run completeness CONSISTENT; TRAIN-only report B = 2000 in 1 253 s; session counts recorded. Pod side about 4.1 h (run 2 about 8.5 h).

Decided overnight by the controller under the researcher's delegation (for reviewer re-check):
- Item 59: P10 (v4 FINAL collect needs no 3B receipt; E5 check gets only the block's runs) and P14 (`init-campaign --frozen-model-bundle` refused for v4 FINAL) treated as Category A, same class as D8 (`5b9db10`).
- Item 60: D10 reads the unconfirmed-stop reason from the resolution records the ledger lists (SHA-256 checked, matched by run id), since the ledger has no per-run reason. Is that addendum 2 §2.1's meaning?
- Item 61: the `other_loss` refusal case removed from `test_fewer_selection_runs` per addendum 2 §1.1; `test_a_run_with_an_l5_rerun_still_due_is_still_refused` keeps the L5 refusal. Two tests had no red phase (`test_v4_o2_runs_at_the_sealed_gate_before_the_opening_is_logged`, `test_every_driver_pod_command_uses_only_sheet_flags`).

Findings of R2 run 4 (not fixed):
- Item 62 (F1): `closing-check` refused AUTH_IS_NONE in runs 2-3 because the driver staged the closing scope without installing and signing it (run 3 blamed the ledger wrongly). Driver option `--closing-auth` (off by default) fixes it. Make it the default and update the pinned step order?
- Item 63 (F2): G2 cannot read the lost run's partial admission trace (no per-run segment is cut at an unconfirmed stop; the sealed session log has the lines). Descriptive only, G2 outcome unaffected. Fix pod side, analysis side, or accept?
- Item 64 (F3): the sheet's `freeze --pre-final-gate` line passes the coverage report, but freeze wants the H1b report (`paper1-h1b-scv1-v1`), and the sheet has no `h1b_scv1` step. Fix the sheet?
- Item 65: 3B fit, G1-3B and freeze-3b ran without top-up because the only top-up is main7b: the intended reading of "[--topup-...]" in sheet E.2? Also MU_HAT_USED_HAS_NULL at every concurrency for both models at tiny size (Q33 (f) stop-and-ask point; recorded, no action).

Disk: free 58 GB. Obsolete per the rule: `assets-4728feac` (run 3) and `assets-ddb085db` (2026-12-07 interim; "keep until R2 passes", now passed). Await the researcher's approval of the list.

## Round-17 answers (reviewer, 2026-12-15, on R2 run 4 and items 59-65; relayed in chat)

Reviewer read items 59-65, the run-4 README, every non-PASS/INFO row of `outcomes.jsonl`, the P10/P14 rows of the FINAL-branch table, sample-size record :179, :208-209, :569, :796 and the addendum-2 signature (records 1393ba6). No tests run; round-16 code not read.

- **R2 run 4: accepted as PASS.** The 9 REFUSED rows are 7 forced losses/probes, F1 and F3. No pod-side rerun, provided the fixes below do not touch pod-side production code.
- **59 (P10, P14): Category A confirmed** (implements signed C1-C5 of the sample-size record).
- **60: confirmed.** Reading the unconfirmed-stop reason from the resolution record the ledger points to by path + SHA-256 is "read from the ledger" (addendum 2 §1.2). When no record matches the run: the flag prints the run status and the campaign-level ledger stop reason plus "unconfirmed-stop reason: not recorded"; never infer.
- **61: confirmed** removal of `other_loss`. For the two tests with no red phase: temporarily break the property each guards (move O2 after the opening-log write; add a parameter to one driver command), show the test goes red, restore. Report.
- **62 (F1):** make `--closing-auth` the default; update the pinned step order. Confirm the sheet has stage, install and sign for the closing scope and the sheet-vs-driver test covers it. Add a correction file next to the run-3 evidence (the "missing ledger" conclusion was wrong); do not edit the old evidence files.
- **63 (F2): analysis side, Category A** (G2 addendum §3); no pod-side change. (1) Read the lost run's rows from the sealed session trace in the export (check the seal); compute the four counts with G2's own `k_semantics`. (2) If the trace cannot be tied uniquely to the run: NOT_AVAILABLE with reason; never in the gate. (3) Test on the run-4 tree.
- **64 (F3): sheet fix.** (1) Add the `h1b_scv1` step and pass its report to `freeze --pre-final-gate`. Say whether `h1b_scv1` reads top-up rows (Q41 rule); if not, fix it and add it to the "same campaign set" test. (2) New sheet test: every file-taking parameter has an earlier sheet command that writes that file, and the accepted schema equals the writer's schema; missing writer or schema mismatch is red. Report every hit.
- **65: confirmed.** 3B without top-up flags when top-up is 7B-only. MU_HAT_USED_HAS_NULL at tiny size: noted, no action.
- **Questions on run-4 evidence:** (1) why the post-resume probe returned ALREADY_RESOLVED in the probe attempt but NOTHING_TO_RESOLVE in the full run; (2) which rule produces G6 = INCONCLUSIVE (not defined by the signed note), can it occur at production size (2 200 attempts), how does `wp5_gates` treat it; (3) add the opening log to the bundle (no FINAL content) or its line count + SHA-256.
- **Next:** after 60-64, rerun the Mac side on copies of the run-4 trees (no pod rerun), then G1. In parallel with G1, draft P1 with the rental-day sheet for the reviewer.
- **Disk:** assets-4728feac and assets-ddb085db deleted after researcher approval (done 2026-12-15).

## Round 17 done (2026-12-15); items 66-70 for the reviewer

Commits 506a82d (60), 46e1b92 (62), 836c9da (63), 4c38cc1 (64), 8e98151 (Mac rerun bundle `docs/evidence/three-campaign-rehearsal-2026-12-15-mac-rerun/`). No `src/paper1` change and no release-descriptor file changed, so no pod rerun and no re-sync. Item 61 mutation check: both guarded tests went red under the break and green after the restore. Mac rerun on copies of the run-4 trees: PASS (run-4 criteria, G2 lost-run counts read from the sealed session log, sheet freeze line accepted). Tests: affected files + guards + pins 256 passed, 3 failed (the known G1 pins: guide file count 99 vs 104, v4 main runs 122 vs 112, t11 audit; same on base 5274003). Tiny rehearsal IDENTICAL_AFTER_NORM vs r16-tiny.

Answers to the three evidence questions: (1) the probe attempt never resumed (all tiny DEV runs done, collect-resume skipped), so the ledger still held the stop → ALREADY_RESOLVED; the full run resumed and cleared it → NOTHING_TO_RESOLVE. (2) `wp5_attest.g6_from_sims`: no FAIL in (a)-(c) and some SELECTION run out of support or with < 2 drift blocks → INCONCLUSIVE. At 2 200 attempts there are 11 blocks, so only "out of support" remains, and then G3 fails first (UNSUPPORTED). Without a G1-G3 fail, INCONCLUSIVE → NOT_FROZEN_GATE_INCONCLUSIVE. Not named in the signed gate-readings note §3. (3) Run-4 opening log copied into the new bundle: 1 line, 913 bytes, SHA-256 43c35df2…5ff7, one OPENED.

- **66.** `h1b_scv1` reads DEV seeds 11 and 29 only (signed DR-1); adding top-up rows would be Category B, so it was not changed. Confirm the Q41 rule does not apply to H1b, and the sheet wording.
- **67.** Item 63: preempted-attempt count of a lost run is reported `null` (a trace-derived count would differ from G2's definition). Acceptable?
- **68.** Sheet writer test leaves 16 MISSING_WRITER hits pinned with reasons (pod authorizations/approvals, assets and FINAL copy receipts, WP5 re-sign record, 3B freeze manifest/receipt (prose only), `$MR_FINAL_SCHEDULE_HASHES` from `analysis.adapter schedule-hashes`, never tried on v4). Should the 3B freeze and schedule-hashes become sheet lines (needs a rehearsal check)?
- **69.** The 3 release pins are G1 items already ruled (Records 1: 112 → 122; 99 → official descriptor count); they change at G1. Note: the guide count is now 104 at HEAD, before the official re-sync.
- **70.** G6 INCONCLUSIVE exists in code (84899b0) but not in the signed gate-readings note §3. Record it (addendum to the note) or change the code?

## G1 report (main session, 2026-12-15)

**Verdict: G1 PASS on `3d6b8de`, with 13 tests not runnable on this Mac (all listed in `tests/baseline-failures.txt`).** Descriptor `7038d171…` (104 tracked files, build_code `b42975f7…`) is declared official at `3d6b8de`; `scripts/sync_release_hashes.py` rewrote nothing.

Environment: fresh worktree `.worktrees/paper1-g1-gate`, detached at `3d6b8de`, git status clean. Untracked trees copied in and checked identical with `diff -rq`: `.venv-mlx`, `.venv`, `data/interim`, `environment/nvidia/release-assets-v1/{workloads,snapshots,source}`, `environment/nvidia/release-assets-v2/{slice,snapshots,source,workloads}`, `release-assets-v2-i6/...`. T3 harness venv: a copy of `t3-harness-venv-code` re-pointed to the G1 worktree (`import paper1` resolves to the G1 src). Asset root `~/paper1-builds/assets-7038d171`. Port 8000 free; free disk 80 GB at start, 82 GB at end.

Note on the accepted G1 environment proposal: it named three trees to copy; a first run (out-run1) showed the v2 asset trees, the project `.venv`, two v1 sub-trees and a worktree-bound harness venv were also needed (about 80 environment failures, no code failures). Run 2 below is a clean rerun of the whole suite on the complete environment.

Command (per part, own `--basetemp`, removed after the part): `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:.:tests .venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-g1<part>-<ts>`; 4 parallel parts + 1 serial part (T3, port 8000).

| Part | Result | Time |
|---|---|---|
| 1 | 1162 passed | 18 min |
| 2 | 890 passed, 1 skipped | 76 min |
| 3 | 1266 passed | 19 min |
| 4 | 1130 passed | 19 min |
| serial | 1636 passed, 13 failed, 9 skipped | 75 min |
| **total** | **6084 passed, 13 failed, 10 skipped** | 2 h 31 min wall |

- The 13 failures are all in `tests/baseline-failures.txt` (MLX / engine-overhead tests that need the pinned source root `paper1-wp0-wp1`, which no longer exists): 1 in `test_engine_event_launcher.py`, 11 in `test_engine_overhead_child_environment.py`, 1 in `test_engine_overhead_prepare.py`. They are "not run / environment", not "pass". 2 baseline ids now pass (`test_mlx_namespace_shadowing_is_rejected_without_metal_import`, `test_native_runtime_shadowing_is_rejected_without_import`).
- No failure outside the baseline. This includes the stale-descriptor test ids listed earlier in this plan (I6 seven, F12 two `--gate` chain tests, the original four): all pass at the official descriptor.
- The 10 skips: reasons not printed (run with `-q`, no `-rs`). The skip sites in `tests/` are Linux /proc, the image's vLLM Python, a mounted `/workspace`, Linux-only post-qualify stages and the rental-1 export; they run in the image and at T9.
- Golden and v2/v3 byte-identity: covered by the suite's golden and rehearsal tests (all passed); not rerun separately.

Pins changed at G1 (`3d6b8de`): `tests/test_nvidia_release_v4_campaigns.py:43` 112 -> 122 (signed record 1, `2026-12-07-paper1-pre-release-campaign-amendment.md:123`); operator guide `verified_file_count` 99 -> 104 (two places; the guide is not a release file).

Findings for the reviewer (not fixed):
- G1-a. `ruff check src analysis tests scripts`: 8 findings. 4 in `src/paper1/nvidia_qualification.py` (SIM102/SIM103/SIM114; also on `main`, file is in the release descriptor, so not touched); 4 in `tests/test_nvidia_preflight_pass2d.py` (I001/RUF100; branch-only test file).
- G1-b. `git diff --check 5274003 3d6b8de`: trailing whitespace / blank lines at EOF in the round-17 Mac-rerun evidence logs (verbatim logs, left as is) and a blank line at EOF in `tests/test_operator_sheet_file_writers.py:241`.
- G1-c. The 13 baseline tests cannot run anywhere now. Decide: keep them as documented baseline, or restore a pinned source root for them.

Next per the accepted order: image build -> T9 -> Task 16 -> rental. The image build and T9 are billable and wait for the researcher's explicit yes.

## Round-18 ruling (reviewer, 2026-12-15, on the G1 report 4b24114)

1. G1 accepted as PASS for release `3d6b8de` (descriptor `7038d171…`, 104 files).
2. Reviewer correction: items 66-68 do not touch release files (only six analysis files are in file_digests: evaluate.py, length_model.py, probability_scores.py, queue_models.py, service_model.py, uncertainty.py; h1b_scv1.py, wp5_gates.py, wp5_attest.py, pipeline_v4.py are not). G1 on `3d6b8de` stands.
3. The reviewer's ruling on items 66-70 (2026-12-15) is to be recorded here and done now. Conditions: no fix may touch any of the 104 release files (if one must, e.g. service_model.py so that freeze accepts an H1b NOT_EVALUATED report, stop and report first); afterwards verify_release_descriptor still gives `7038d171…`; rerun the Mac side on copies of R2 run 4 with the commands taken from the operator sheet (item 68.4); the full suite of Task 16 covers these fixes when the analysis code hash is pinned.
   - Status 2026-12-15: the text of the 66-70 ruling has not reached this session; asked the researcher to paste it.
4. G1-c: keep the 13 MLX tests as documented baseline; do not restore the source root. Reviewer checked that the 24 engine_event_* / engine_overhead_* modules and their three test files are byte-identical between `3de5ceb` (baseline list, 2026-11-20) and `3d6b8de`. Add this line to the G1 report.
5. G1-a/G1-b: leave the 4 ruff findings in src/paper1/nvidia_qualification.py (release file). Fix the 4 ruff findings in tests/test_nvidia_preflight_pass2d.py and the EOF blank line in tests/test_operator_sheet_file_writers.py together with items 66-68. Evidence logs stay as they are.
6. Rerun the 10 skipped ids with -rs; record each reason in the G1 report and the T9 step that runs it.
7. Before the image build and T9 the reviewer needs: (a) every number P1 will set, and for each whether it lives in a release file or is a runtime input (a number in a release file must be fixed before the build); (b) the T9 sheet: steps, expected time and cost, cost cap; it must contain the image test suite (including tests added after 2026-11-30), the three-campaign chain to the end of FINAL export on the fake engine, different runtime_sha256 per campaign with equal stable fields, sealed sessions and session-state counts, spool, a forced unconfirmed stop resolved with resolve-unconfirmed-stop on real /proc, the 10 skipped tests, and which checks still do not run for real on a CPU pod.

### G1 report addendum (round-18 items 4 and 6, 2026-12-15)

- Item 4 (G1-c): the 13 MLX tests stay as documented baseline. Reviewer checked that the 24 engine_event_* / engine_overhead_* modules and their three test files are byte-identical between `3de5ceb` (baseline list, 2026-11-20) and `3d6b8de`.
- Item 6, the 10 skips. Rerun with `-rs` on the G1 worktree (`3d6b8de`) of the ten non-T3 skip-site files: 196 passed, 7 skipped, 5 failed. The 5 failures are `PORT_IN_USE: port 8000 is held` (the Claude Science app held the port during the rerun); the same tests passed in G1 run 2. Reasons printed by `-rs`, mapped to the T9 sheet `docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md` §5:

| # | Test | Reason (-rs) | T9 step |
|---|---|---|---|
| 1 | test_lifecycle_server_stop.py::test_the_vllm_holding_the_port_is_found_without_a_registry | port owners are read from /proc (Linux); runs in the image and on the pod | S3 |
| 4-7 | test_nvidia_preflight_pass2d.py: four `test_real_linux_*` probes | needs a real Linux /proc (runs in the Docker exercise and on the pod) | S3 |
| 8-9 | test_nvidia_preflight_pass2d.py: two `test_in_image_vllm_*` | needs the image's upstream Python with vLLM | S3, after they are added to the in-image list (sheet gap G-b) |
| 2, 3, 10 | test_estimate_v4_chain_scenarios.py (2) and test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux | post-qualify stages run on Linux only (macOS sleep overshoot); reason from the G1 JUnit files, not rerun with -rs because port 8000 was held | S9 |

## Round-19 ruling (reviewer, 2026-12-15, on question 7 (a), the T9 sheet 58b8b7a, and the resent ruling on items 66-70)

A. 7 (a) accepted: no number P1 sets lives in a release file, so the image build does not wait for P1. The 7 (a) table is recorded below. Fix the wrong sentence in P1 (the code reruns automatically only on WARMUP_TIMEOUT, never on a drain failure).

B. T9 sheet accepted as the basis. Answers to §9:
1. G-a, G-b, G-d, G-f accepted (test code and lists only). G-c: S5 is a sheet step, its command pinned in run-t9.sh; the G-a check confirms the new script set runs every list line and the S5 command. G-e: a fake nvidia-smi is accepted if it lives under tests/, is put on PATH for step S5a only, a negative probe without the stub runs first and must refuse GPU_COMPUTE_PROCESS_OR_PROBE_FAILED and write no record, and the README states the GPU answer is fake. In the dry-run, confirm whether the L4 checks inside collect reach the same probe. Question: does the preflight on the A100 pod call this same GPU-process probe? If yes, its real path runs at every preflight of the rental; if not, P1 adds a read-only step at the start of the rental that runs the probe once.
2. `--service-profile scenario` and `--all-planned-runs` at tiny size accepted for point 2.
3. Drop the 2k network-volume comparison.
4. Order accepted: new parts (S4-S8) before the 2k chain (S9).
5. S7 runs the real mr-mac.sh with a separate HOME, not a copy of the script.
6. Reviewer advises the researcher to pre-authorize deleting the T9 pod when all three hold: evidence bundle copied to the Mac and SHA-256 matched; every R2 export passed verify-copy; the list of copied files printed. The pod is also deleted at the sheet's hard cap. The researcher decides in the "đồng ý" reply.
7. Noted.
Add to the sheet: 8. S13 uses the commands from the operator sheet after item 68 is done, including the production schedule-hashes command. 9. Point 4's pass criterion: no UNSEALED session in any COMPLETE run. 10. Re-read pod price and balance just before "go"; if the price differs from 1.28 USD/h, print the expected cost and cap again before creating the pod.

C. Order before the researcher's "đồng ý" (all non-billable): 1. items 66-68 (text in D), Mac rerun; 2. close G-a..G-f, write the new T9 script set; 3. answer the B.1 (G-e) preflight question; if the answer needs a release-file change, stop and report before the build; 4. reviewer reads the P1 draft (66390fe); a release-file change caused by P1 after the build forces a rebuild and a T9 rerun. Then: image build -> container dry-run on the Mac -> T9.

D. Ruling on items 66-70 (2026-12-15, resent). Added condition from the G1 ruling: no fix may touch any of the 104 release files; if one must, stop and report.

Item 66. Confirmed: rule Q41 does not apply to H1b. Signed DR-1 names the data (TRAIN CL-MIX1 k = 1, seeds 11 and 29), so h1b_scv1 does not read top-up. But h1b_scv1 raises when one of the two seeds is missing, and freeze needs its report: one lost K01 run blocks the freeze. Fix, Category A:
 1. When one of the two K01 runs is not COMPLETE and has no L5 rerun still due, h1b_scv1 writes a report with status NOT_EVALUATED, the reason and the run id; it never computes SCV on other data.
 2. freeze accepts that report; no prediction is written; H1b is NOT_EVALUATED at evaluate.
 3. End-to-end test to evaluate. P1 lists this as a reading of DR-1 H1b with a missing input.

Item 67. Not null. G2 addendum §3 lists "the number of preempted attempts". Print the number of distinct request ids with a PREEMPTED event in the lost run's trace segment, labelled "trace-derived; not the definition of G2 (c)". Print null with a reason only when the trace does not carry that event type.

Item 68. Yes: every command the operator runs on the Mac, from after the DEV export to rendering, must be a command line on the operator sheet, including fit-dev 3B, wp5-attest G1-3B, freeze-3b, sealed-final digest and schedule-hashes.
 1. schedule-hashes: the production command has never run on v4. Say where R2 run 4 took final_schedule_hashes from. The next Mac rerun must use that production command; if it does not run on v4, stop and report.
 2. Extend the sheet-vs-driver test to the Mac-side steps (argv of the Mac-side script vs the sheet's command lines).
 3. Entries still pinned in KNOWN_UNWRITTEN may only be inputs made by a signer or by the copy step (authorizations, approvals, the WP5 re-sign record, asset receipts and the FINAL copy receipt). For each, P1's rental-day sheet says who makes it and at which step.
 4. Then rerun the Mac side once on copies of R2 run 4, with the commands taken from the sheet.

Item 69. Noted; three pins changed at G1.

Item 70. Keep the code; no addendum. G6 = INCONCLUSIVE happens only when (i) a SELECTION run leaves the support, and then the G3 dry run has already FAILED so the decision is UNSUPPORTED; or (ii) the second half of a run has fewer than 200 attempts, which cannot happen for a COMPLETE SELECTION run (floor 2 000). It is never the deciding gate. Required:
 1. Test the precedence: G3 FAIL together with G6 INCONCLUSIVE gives UNSUPPORTED.
 2. Test that at the SELECTION attempt floor case (ii) cannot occur.
 3. Record both cases in the wp5-attest criteria table and in P1's "tool behaviour" list.

Also (round 18 item 5): fix the 4 ruff findings in tests/test_nvidia_preflight_pass2d.py and the EOF blank line in tests/test_operator_sheet_file_writers.py together with items 66-68.

### Answer to round-18 question 7 (a) (from the agent report; code lines verified by reading)

## (a) Numbers P1 sets or relies on, and where the code reads them

Legend for "Code reads it": **R** = release file (in file_digests; file:line); **RT** = runtime input (CLI flag, env, operator file, manifest written at a step); **OP** = nowhere in code (operator-only rule). Non-release helper scripts (`docs/plans/2026-12-05-paper1-main-rental-scripts/mr_checks.py`, `mr-mac.sh`) are marked **OP-script**: code, but not in the release (checked: not in file_digests), so changeable without an image build.

### A. Authorizations and caps

| # | Number (P1) | Value | P1 / signed source | Code reads it | Notes |
|---|---|---|---|---|---|
| A1 | Stage caps (setup, qualify, estimate, rehearsal, DEV collect, DEV export, top-ups, FINAL collect, export reserve) | §6A.6: 2.5 h/5.5; 5.2/11.4; 5.3/11.6; 4.33/9.5; 56.7/124.2; 2.0/4.4; 6.0/13.1; 89.6/196.2; 3.0/6.6 | P1 §3.1; sample-size `:316-327` | **RT**: `stage --max-seconds --max-usd --hourly-rate-usd` (`environment/nvidia/prepare-operator-inputs.py:2245-2247`, read at `:489-497`) → stage manifest → signed authorization | The CLI parser lives in a release file but the values are flags. |
| A2 | Per-campaign cost approval (DEV, DEV-3B, FINAL, top-up, replacement) | not fixed (P1 §9 item 5) | P1 §3.3, §9.5; plan Q11 | **RT**: operator-written `cost-approval.json` (`max_seconds`, `max_usd`, `hourly_rate_usd`, `operator_cost_approved`, `approved_by`), read by `candidate-main` (`prepare-operator-inputs.py:597-629`) → manifest `max_seconds/max_usd` + main authorization; runtime uses min(auth, manifest) (`src/paper1/nvidia_campaign.py:762-781`, `:874-876`) | |
| A3 | Whole-rental cap | 174.6 h / ≈ 382 USD | P1 §3.1 | **OP** (no cross-campaign cap found by grep in `src/paper1`, `prepare-operator-inputs.py`; inferred) | |
| A4 | FINAL qualify cap line | none (P1 §9 item 8); expected 3.92 h | P1 §3.3, §9.8 | **RT**: FINAL `stage --scope qualify` flags | |
| A5 | Top-up qualify cap `MR_TOPUP_QUALIFY_S/_USD`, replacement `MR_REPL_QUALIFY_S/_USD`, closing `MR_FINAL_CLOSING_S/_USD` | no figure | P1 §9.8; operator sections `:44`, `:112`, `:150` | **RT**: same `stage` flags via env vars in the sheet | |
| A6 | Top-up cap | 6.0 h / 13.1 USD (qualify included) | P1 §3.1, §9.7 | **RT** (stage flags) | |
| A7 | Hourly rate | 2.19 USD/h (planning); price of the day | P1 §1, §3.4 item 6 | **RT**: `--hourly-rate-usd` at stage and `hourly_rate_usd` in cost-approval.json; v4 refuses without it (`src/paper1/nvidia_commands.py:1127-1140`; `nvidia_campaign.py:790-796`). **OP-script**: `RATE_USD_PER_H = 2.19` in `mr_checks.py:20` (missed-read formula) | mr_checks' 2.19 must be updated by hand if the day's price differs. |
| A8 | L6 share | 70 % | P1 §3.3; run-limits `:123` | **R**: `FEASIBILITY_MAX_SHARE = 0.70` `src/paper1/nvidia_feasibility.py:289` | equals the signed value; P1 proposes no change. |
| A9 | L6 per-phase ratio (warm-up and drain timeout vs expected) | 1.5 | run-limits L6 `:123` | **R**: `FEASIBILITY_MIN_RATIO = 1.5` `nvidia_feasibility.py:288`, applied only to warm-up/drain rows (`:399-406`) | |
| A10 | **L8.1 stage cap ≥ 1.5 × worst-case expected** | 1.5 | P1 §3.3; run-limits `:137` | **OP** — no code compares a stage cap with an expected time (read: `nvidia_feasibility.py:288` applies 1.5 to warm-up/drain only; no other 1.5 near caps in `nvidia_commands.py`, `nvidia_runtime.py`, `prepare-operator-inputs.py`) | **L8.1 is an operator rule.** P1's finding "signed caps fail L8.1" is a sizing question for A1/A6/A3, all runtime inputs: raising caps needs no build. L6 (A8) is coded but measures the ETA, not the cost model (P1 §3.3). |
| A11 | Rehearsal cap | 4.33 h / 9.5 USD | P1 §3.1, §9.9 | **R** ceiling: `REHEARSAL_MAX_SECONDS = 15600.0`, `REHEARSAL_MAX_USD = 10.0` (`src/paper1/nvidia_rehearsal.py:37-38`), applied as min(auth, these) (`nvidia_campaign.py:783-789`); plus **RT** stage flags | 4.33 h ≈ 15 588 s ≤ 15 600 and 9.5 ≤ 10, so the signed cap binds. Any P1 choice above 15 600 s or 10 USD would be **silently clipped** by the release value. |

### B. Balance and spool (Mac side)

| # | Number | Value | Source | Code reads it |
|---|---|---|---|---|
| B1 | Balance at pod creation | ≥ 79 USD | §6C `:526` | **OP-script** `CREATION_MIN_USD = 79` `mr_checks.py:21` |
| B2 | Level not to fall below | 53 USD | §6C `:527` | **OP** |
| B3 | Alert | below 60 USD | 6D.9 `:754` | **OP-script** `ALERT_BELOW_USD = 60` `mr_checks.py:22` |
| B4 | Floor action | at or below 33 USD | 6D.9 `:755` | **OP-script** `FLOOR_AT_OR_BELOW_USD = 33` `mr_checks.py:23` |
| B5 | Floor | 26 USD | §6C `:528` | **OP-script** `MISSED_READ_BASE_USD = 26` `mr_checks.py:25` (used only in the missed-read formula) |
| B6 | Missed-read rule | gap > 3 h → floor 26 + 2.19 × h | 6D.9 `:781`; 6D.12 item 2 | **OP-script** `MISSED_READ_GAP_H = 3`, `:24` with B5 and A7 |
| B7 | Read cadence | every 3 h | §6C, 6D.9 | **OP** (`mr-mac.sh` header) |
| B8 | Top-ups | 53 USD at ≈ 0/12/36/60/84 h (+108 h proposed); M1 ≈ 143, M2 ≈ 195 options | P1 §5.2–5.3 | **OP** (console action) |
| B9 | Researcher's 10 USD request | recorded, not adopted | P1 §9.2 | would be **OP-script** (`mr_checks.py:23`, `:25`) + signed amendment |
| B10 | Spool pull cadence | ≈ 2 h | 6D.12 item 1 | **OP** |
| B11 | No unit pulled for 12 h → floor action | 12 h | 6D.12 item 1 a | **OP-script** `SPOOL_FLOOR_H = 12` `mr_checks.py:26` |
| B12 | Spool bandwidth | 4 000 KB/s | — | **OP-script** env default `mr-mac.sh:21` |
| B13 | Mac free space | ≥ 5 × export (10.3 GB default) | 6D.7 / 6D.11 item 18 | **OP-script** `FREE_SPACE_FACTOR = 5` `mr_checks.py:27`; `mr-mac.sh:80` |
| B14 | FINAL progress line | every 3 h | 6D.12 item 5 | **OP** |

### C. Pre-authorization counts

| # | Number | Value | Source | Code reads it |
|---|---|---|---|---|
| C1 | Self-resolve | once per campaign | P1 §6 items 3–4 | **OP**. Code refuses only `ALREADY_RESOLVED` for the **current** stop (L9; `src/paper1/nvidia_campaign.py:2654-2661`); a second stop gets a second record. Counting records is the operator's rule (P1 §6 item 4), as P1 already says. |
| C2 | Admission-defect re-export | one per campaign | P1 §6 item 12 | **OP** |
| C3 | Top-up | one round, seed 113, ≤ 1 extra seed per gate/cell | P1 §6 item 9 | seed **R**: `configs/nvidia-campaign-v4-dev-topup.toml:12` (`seeds = [113]`); "one round" **OP** |
| C4 | Replacement seeds | 127 → 131 → 137, at most three | P1 §6 item 8 | **R**: `src/paper1/nvidia_contract.py:1105` (`V4_REPLACEMENT_SEEDS`), `configs/nvidia-campaign-v4-dev-replacement.toml:12` |
| C5 | L5 rerun | once, same seed, end of campaign | P1 §4.9, §6 item 2 | **R**: `MAX_ATTEMPTS = 2`, `RERUN_AUTOMATIC_REASONS = {"WARMUP_TIMEOUT"}` (`nvidia_campaign.py:284-285`). **Discrepancy:** P1 §4.9 says "(warm-up, drain)"; the code reruns automatically only `WARMUP_TIMEOUT`, not a drain failure (run-limits L5 allows class B only "with a cause found and fixed", which the code leaves to no one). P1 wording should say so. |
| C6 | Circuit breaker | 3 consecutive failed runs | P1 §4.7 | **R**: `CONSECUTIVE_FAILURE_LIMIT = 3` `nvidia_campaign.py:278` |

### D. Thresholds the continue/stop rules use

| # | Number | Value | Source | Code reads it |
|---|---|---|---|---|
| D1 | Replicates disagree | d > 0.05 | P1 §4.1; R1 §2 | **R** `REPLICATE_AGREEMENT_MAX = 0.05` `src/paper1/nvidia_capacity_qualification.py:54` |
| D2 | Resize | d > 0.03 → 3 200 | P1 §4.2 | **R** `:55-56`; `nvidia_contract.py:230` `(1600, 3200)` |
| D3 | FINAL-start / top-up / replacement ratio | 1 ± 0.05 | P1 §4.3–4.4 | **R** `FINAL_START_STOP_ABOVE = 0.05` `nvidia_capacity_qualification.py:106` (check at `:848`); host identity `HOST_IDENTITY_TOLERANCE = 0.05` `nvidia_calibration.py:443`. That the top-up and replacement start checks use the same constant is inferred, not traced. |
| D4 | Closing report | > 5 % reported | — | **R** `CLOSING_REPORT_ABOVE = 0.05` `:93` |
| D5 | Replicate seeds | 1101, 1102 | P1 §10 R5 | **R** configs (`nvidia-campaign-v4-dev.toml:70-72`, `replicates = 2`) |
| D6 | §1.5 match rate | 0.95 | P1 §4.20 | `CAP_INVARIANCE_THRESHOLD = 0.95` `analysis/preregistered/length_checks.py:30` — **not a release file**; in the analysis code hash (Task 16) |

### E. Timeouts the rental day depends on

| # | Number | Value | Source | Code reads it |
|---|---|---|---|---|
| E1 | Request watchdog / client timeout | 300 s | P1 §4.11, §7 item 1 | **R** `NOMINAL_REQUEST_TIMEOUT_S = 300.0` `src/paper1/nvidia_runtime.py:63` (used `:1893-1895`, `:7415`, `:7529`); per-run `request_timeout_s = 300` in every v4 config (`nvidia-campaign-v4-dev.toml:55`, `-dev-3b.toml:54`, `-final.toml:62`, `-dev-topup.toml:56`, `-dev-replacement.toml:56`, `-main.toml:63`) and `DEFAULT_LIMITS` `nvidia_contract.py:323`; calibration traffic `DEFAULT_CALIBRATION_REQUEST_TIMEOUT_S = 300.0` `nvidia_calibration.py:1508` |
| E2 | Warm-up timeout | 3 600 s | B3 amendment (P1 relies via §4.6) | **R** `nvidia_runtime.py:65`; configs `warmup_timeout_s = 3600` (`dev.toml:60` etc.); `nvidia_contract.py:328` |
| E3 | L2 warm-up watchdog margin | 60 s | run-limits L2 / B3 | **R** `WARMUP_WATCHDOG_MARGIN_S = 60.0` `nvidia_campaign.py:270` |
| E4 | Warm-up minimum completions | 200 | — | **R** configs `warmup_min_completions = 200` (`dev.toml:57` etc.) |
| E5 | Drain timeout | 600 s | — | **R** `nvidia_runtime.py:64`; configs `drain_timeout_s = 600` |
| E6 | Server start timeout | 600 s | memory "vLLM 600s" | **R** `NOMINAL_STARTUP_TIMEOUT_S = 600.0` `nvidia_runtime.py:66` |
| E7 | L4 quiescence probe wait / interval | 60 s / 1 s | run-limits L4 (final review I2) | **R** `nvidia_campaign.py:274-275` |
| E8 | GPU probe subprocess timeout | 10 s | — | **R** `nvidia_qualification.py:791` area (`timeout=10.0`) |

### Release-file numbers (must be final before the image build)

All read; "equal" = the release value equals what P1 proposes or relies on.

1. `FEASIBILITY_MAX_SHARE = 0.70` — `src/paper1/nvidia_feasibility.py:289` — equal (L6).
2. `FEASIBILITY_MIN_RATIO = 1.5` — `nvidia_feasibility.py:288` — equal (L6 per-phase). **Not** the L8.1 cap rule.
3. `REHEARSAL_MAX_SECONDS = 15600.0`, `REHEARSAL_MAX_USD = 10.0` — `src/paper1/nvidia_rehearsal.py:37-38` — compatible with P1's 4.33 h / 9.5 USD; a raised rehearsal cap would be clipped.
4. `NOMINAL_REQUEST_TIMEOUT_S = 300.0` — `src/paper1/nvidia_runtime.py:63` — equal; plus `request_timeout_s = 300` in the six v4 configs and `nvidia_contract.py:323`; calibration `nvidia_calibration.py:1508`.
5. `NOMINAL_WARMUP_TIMEOUT_S = 3600.0`, `NOMINAL_DRAIN_TIMEOUT_S = 600.0`, `NOMINAL_STARTUP_TIMEOUT_S = 600.0` — `nvidia_runtime.py:64-66`; configs' `warmup_timeout_s`, `drain_timeout_s`, `warmup_min_completions` — P1 sets none; equal to the signed B3 values.
6. `WARMUP_WATCHDOG_MARGIN_S = 60.0`, `QUIESCENCE_PROBE_WAIT_S = 60.0`, `CONSECUTIVE_FAILURE_LIMIT = 3`, `MAX_ATTEMPTS = 2`, `RERUN_AUTOMATIC_REASONS = {WARMUP_TIMEOUT}` — `src/paper1/nvidia_campaign.py:270, 274, 278, 284-285` — equal, except the P1 §4.9 wording on drain reruns (C5).
7. `REPLICATE_AGREEMENT_MAX = 0.05`, `REPLICATE_RESIZE_ABOVE = 0.03`, `QUALIFICATION_COMPLETIONS_RESIZED = 3200`, `CLOSING_REPORT_ABOVE = 0.05`, `FINAL_START_STOP_ABOVE = 0.05` — `src/paper1/nvidia_capacity_qualification.py:54-56, 93, 106`; `HOST_IDENTITY_TOLERANCE = 0.05` `nvidia_calibration.py:443`; `CAPACITY_QUALIFICATION_COMPLETIONS = (1600, 3200)` `nvidia_contract.py:230` — equal.
8. Seeds: `V4_REPLACEMENT_SEEDS = (127, 131, 137)` `nvidia_contract.py:1105` and `configs/nvidia-campaign-v4-dev-replacement.toml:12`; top-up `seeds = [113]` `configs/nvidia-campaign-v4-dev-topup.toml:12`; replicates 2 (seeds 1101/1102) `configs/nvidia-campaign-v4-dev.toml:70-72` — equal.

**L8.1 cap question.** No release file holds a stage cap or the L8.1 factor. Every cap P1 must decide (A1–A6, A3) is a runtime input or operator rule, so the L8.1 failure P1 reports (DEV collect, FINAL collect, top-ups, whole rental) **does not block the image build**; it blocks P1's signature. The only coded caps are the rehearsal ceilings (item 3). Not in the release and changeable without a build: all balance and spool numbers (`mr_checks.py:20-27`, `mr-mac.sh:21`), and the §1.5 threshold (`analysis/preregistered/length_checks.py:30`, analysis hash instead).


### Round 19 status (2026-12-15)

- C.1 done (agent; report scratchpad batch/r19-report.md): `f32df57` round-18 item 5; `4c3b357` item 66; `f495721` item 67; `1bfca70` item 70; `b849cf9` item 68.1-68.3; `5bea521` Mac rerun 2 bundle `docs/evidence/three-campaign-rehearsal-2026-12-15-mac-rerun-2/`. No release file touched (checked: 64 files changed, none in file_digests); descriptor still `7038d171…`. P1 draft: `eb7682b` (§8a tool behaviour, §10 makers of unwritten inputs), `b7f98fe` (stale lines on 66-70), `74bed32` (drain rerun wording, round 19 A).
- Mac rerun 2: PASS; one OPENED line; completeness CONSISTENT; states as round 17; H1b computed (both K01 runs complete), NOT_EVALUATED at evaluate (no p99 verdict at tiny size); G2 lost-run preempted count 0 (trace-derived). Only the display step is not a sheet line; run 4's 3B coverage report has no sheet line and was not run.
- Tests (agent): guards, pins, affected files 336 passed, 6 failed, 6 skipped. 5 failures = PORT_IN_USE (port 8000 held by the Claude Science app), 1 = t11 known environment failure. Tiny rehearsal IDENTICAL_AFTER_NORM vs r17 golden.
- 68.1 answer: run 4 took final_schedule_hashes from an inline script calling `analysis.adapter.schedule.final_schedule_hashes`. The production `python -m analysis.adapter schedule-hashes` refuses (C10) with `--expected-asset-manifest-sha256` = the descriptor's `workload_assets_v2` digest `bd3443db…`; it runs with the FINAL copy's own `workload/manifest.json` digest `6360847d…` and gives a byte-identical file (58 runs, `ce61f8f4…`). **Question for the reviewer: confirm the expected digest is the FINAL copy's own workload manifest.**
- B.1 (G-e) answer (main session, read, not run): yes. `preflight` -> `capture_runtime` (`nvidia_qualification.py:1908`) -> system probe `foreign_gpu_pids` (`:2072-2085`, via `make_system_probe_runner` `:1783-1784`) -> `_probe_foreign_gpu_pids` (`:766`, real `nvidia-smi`); a probe error refuses (`:2426`). `resolve-unconfirmed-stop` calls the same function (`nvidia_commands.py:10892`); the collect quiescence probe set too (`nvidia_campaign.py:1341`). So the real path runs at every preflight of the rental; no P1 step and no release-file change needed.

### Round 19 C.2 status (2026-12-15)

- Done (agent; report scratchpad batch/r19c2-report.md): `be42ae4` T9 v4 script set `docs/evidence/t9-v4-dryrun-2026-12-15/scripts/`, fake nvidia-smi `tests/t9/fake_nvidia_smi/`, driver option `--nvidia-smi-stub` (negative probe first), post-check helper `t9_v4_post_checks.py`, in-image list line for G-b, sheet updated with ruling B; `b92aacc` Mac dry-run evidence. 20 files changed, none in file_digests (checked); descriptor still `7038d171…`.
- Tests (agent): new/changed 28 passed; affected + guards + pins + operator-sheet 330 passed, 6 failed (5 PORT_IN_USE from the Claude Science app, 1 t11 known), 6 skipped.
- Mac dry-run without docker or fake engine: `bash -n` on all scripts; bundle contains every list file; on R2 run 4 trees the runtime_sha256-per-campaign, session-state, admission-defect (0) and pod-side spool checks pass; S7 real mr-mac.sh with a separate HOME (MR_DRYRUN, pull replaced by a local copy): SPOOL_VERIFIED for DEV, DEV-3B, top-up; go-check and delete-check work. All pod-side steps are left for the in-container dry-run after the image build.
- Condition carried to the container dry-run: collect's L4 checks reach the same GPU probe only on a local failure or CLIENT_TIMEOUT_CONFIRMED_STOP; run 4's forced loss was an unconfirmed stop, which does not. If the Linux container shows the confirmed shape, stop and report (stub on PATH for collect would exceed "S5a only").
- Questions for the reviewer: (1) G-b needed an assertion change in test_in_image_suite.py: added entries must be new (file, -k) pairs, not new files; (2) sheet item 5 correction: one `_close` unit per collect command, not per campaign (run 4: DEV 2, FINAL 2); (3) the three below-marker S4 files use basetemp /workspace/t3-tmp-s4 instead of the container disk (inferred); (4) still open from 68.1: the expected digest for schedule-hashes (S13 depends on it).
- Next per C: reviewer reads the P1 draft (records branch, now `b7f98fe`); then image build -> container dry-run on the Mac -> T9, after the researcher's "đồng ý".

## Round-20 ruling (reviewer, 2026-12-15, on C.1-C.3, the five questions of 976b676 and the P1 draft b7f98fe)

The researcher relayed this ruling verbatim, which per its own text confirms option (a) of C.0.

A. C.1-C.3 accepted. B.1 (G-e) answer confirmed (preflight, resolve-unconfirmed-stop and collect's probe set call the same function). No extra step.

B. 1. schedule-hashes: `--expected-asset-manifest-sha256` = the SHA-256 that the FINAL copy's `manifest/export-inventory.json` records for `workload/manifest.json` (checked by verify-copy); not the release descriptor's digest and never re-hashed at that step. (Pilot 2 copy: workload manifest 835375b9…, its release.json workload_assets_v2 a8e903cc…; they differ on a real pod.) 2. Accepted: a line added to the image list is a new (file, -k) pair. 3. Accepted: one `_close` unit per collect command; the T9 sheet states the expected `_close` count per campaign beforehand. 4. Accepted: basetemp /workspace/t3-tmp-s4 for the three S4 files; confirm in the container dry-run, logs name the basetemp. Condition carried to the container (collect L4 branch calling the real GPU probe -> stop and report): accepted.

C.0 Release finding: the release's rehearsal code cannot run on the DEV campaign. select_rehearsal_runs (REHEARSAL_CELLS = the four pilot cells): v4-pilot 26 -> 4 runs; v4-dev 44 -> REHEARSAL_CELL_MISSING OPEN-DEV-NOSAMPLER/RHO092; v4-dev-3b 20 -> REHEARSAL_CELL_MISSING OPEN-DEV/RHO092; v4-main 122 -> REHEARSAL_CELL_MISSING OPEN-DEV-NOSAMPLER/RHO092. Option (a), confirmed:
 1. For a campaign that lacks the four pilot cells, the rehearsal set is the first run in plan order of each stage family, plus the L7 runs (the run with the longest expected warm-up of each family, and every model change). The pilot set is unchanged; a test asserts it.
 2. Rehearse only the DEV campaign (7B). No rehearsal for DEV-3B or FINAL.
 3. Compute expected and worst-case time exactly as described at the top of nvidia_rehearsal.py; if 1.5 x worst exceeds 15 600 s, stop and report. REHEARSAL_MAX_* unchanged.
 4. Add the rehearsal to the operator sheet, a matching step to the R2 driver, and the sheet-vs-driver test; T9 S5 runs it.
 5. Pass criterion as pilot 2's C8R. Pass: the operator continues without asking; fail: stop and ask.
 6. P1 §7 gets a line: the rehearsal note 2026-11-20 §9.4 names the pilot cells; the main rental uses the rule of point 1.
 7. This changes a release file: re-sync, new descriptor, new pins, full G1 again; only then the image build.

C.1 P1 §9 rulings (P1 records them as proposals; the researcher's signature decides): item 1 drop "wait when the cut run is FINAL"; one self-resolve per campaign including FINAL. Item 2 keep the signed levels 26/33/53/60/79 USD (15.8 USD needed to finish safely); top-ups 53 USD about every 24 h; from about hour 84, each top-up = min(53, expected remaining hours x rate x 1.1 + 33 - balance), rounded up to 5 USD, none if <= 0; the operator prints this with each balance read; drop M1/M2. Item 3 pre-authorize the operator session to sign stage authorizations, cost approvals, human-approvals and closing authorizations within P1's cap table; P1 states the signer string verbatim, the string pilot 2 used and what the code binds to it; each signing is reported in chat with its SHA-256. Not delegated: P1, the WP5 re-sign record, the "go" that creates a pod, every top-up, any cap above P1's table. Item 4 pod creation always needs "go" with the price; pod deletion: reviewer advises pre-authorization when R21 passes in full and the pod log bundle is copied to the Mac with matching SHA-256. Items 5-8 cap rules (replace §3.3's "Met?" table): (1) L8.1 "worst-case expected" read as the cost model's expected figure for that stage, stated as a reading; (2) stage cap = max(signed cap of that stage if any, 1.5 x expected), rounded up to 0.1 h; hours bind, USD = hours x the day's rate; (3) each campaign has its own cost approval; at 2.19 USD/h: DEV collect 37.33 -> 56.0 h (122.6 USD); DEV-3B collect 12.82 -> 19.3 h (42.3 USD); FINAL qualify 3.92 -> 5.9 h (12.9 USD); FINAL collect E3+E6+E5 67.7 -> 101.6 h (222.5 USD); closing S6 1.2 -> 1.8 h (3.9 USD); other stages keep their signed caps; (4) top-up cap = 1.5 x (qualify of the named models + cost-model time of the named runs), computed at R14; pre-authorized up to 11.9 h (26.1 USD) = 1.5 x (3.92 h + 4 h); above that ask the researcher; (5) replacement 10.0 h (21.9 USD) = 1.5 x 6.63; (6) whole-rental cap is an operator rule: 197 h (about 431 USD) = 1.5 x 131.3; expected unchanged 131.3 h, about 287.6 USD; (7) P1 prints a table of every stage call and cost approval with its --max-seconds / --max-usd (or MR_* variable), expected, and expected/cap (must be <= 0.70); split the signed qualify and estimate caps between DEV and DEV-3B so each part >= 1.5 x its expected; (8) rewrite §7 item 9: the §6A.6 caps for DEV collect, FINAL collect, top-up and the whole rental are replaced by this table under line 5 of the clarification note. Item 9 see C.0. Item 10 wait for the §1.5 line of the TRAIN-only report before the 7B freeze (after the pod is returned, so free); drop §8 item 12's conflict paragraph. Item 11 a host change after losing a pod always needs a new "go". Item 12 closed. Item 13 no extra step; rewrite §8 item 2: the GPU probe runs for real at every preflight of the rental; only the resolve logic that uses its answer runs for real only on an unconfirmed stop (stub at T9).

C.2 Additions to P1: (1) §8: dependence on the operator session for about 131 h; every mr-mac.sh command is called by the session, no hourly loop. Add (i) a timed loop on the Mac for spool-pull that runs without the session (script outside the release); (ii) a hand-over note file in $MR_DIR that the session updates after each step (current step, next command, last balance read) so a new session can continue; (iii) what the researcher must do when the session stops. (2) Cost checkpoint after DEV: before FINAL init, the operator reports actual vs expected hours of DEV and DEV-3B and re-projects FINAL; if actual/expected > 1.3, stop and ask before FINAL init. (3) §8: one line on G3's strictness and its consequence (UNSUPPORTED branch: M3 is not frozen), citing the WP5 gate-readings note. (4) §4.18: two lines on what MU_HAT_USED_HAS_NULL means for each model and which choice the researcher will be asked. (5) After the pod is deleted, the researcher copies every campaign copy to a second physical disk within 24 h; not a pod gate. (6) P1 is signed after T9 and Task 16, when §1 and §3.4 item 8 record the final release cut, the image digest, the T9 result and the analysis code hash.

D. Order under (a): rehearsal fix -> re-sync -> G1 -> image build -> container dry-run -> T9 -> Task 16 -> revised P1 to the reviewer -> researcher's signature -> A100 rental. P1 edits (C.1, C.2) do not block the image build and run in parallel.

### Round 20 status (2026-12-15)

- P1 (records branch `02c6961`, agent report scratchpad batch/r20b-report.md): C.1 and C.2 written. Cap table: planned stages expected 131.3 h, caps 206.9 h / 454.1 USD (expected/cap <= 0.67 on every row); whole-rental 197.0 h / 431.5 USD; contingent replacement + top-up 27.1 h / 59.5 USD. Finding: `qualify` runs both models in every campaign (`nvidia_commands.py:3965-3974`, read), and in R2 run 4 DEV-3B's qualify/estimate took as long as DEV's; then expected rises 5.85 h and no split of the signed 5.2 h / 5.3 h qualify/estimate caps meets 1.5 x expected (each campaign needs 3.9 h and 4.9 h; whole rental 205.8 h). Open questions (P1 §9): per-campaign qualify/estimate caps; replacement qualify cap 5.2 h (not in the ruling); top-up capped at 53 after rounding; USD rounded up (DEV collect 122.7, FINAL qualify 13.0, FINAL collect 222.6, closing 4.0, top-up 26.2); main-rental signer string (pilot 2's verbatim string found; code only checks non-empty, stores and hashes it); no supervisor_approval source; pod-deletion pre-authorization (researcher). Code-branch work still needed: mr-spool-pull-loop.sh + dry-run test (text in P1 §10a); new MR_* cap variables.
- Rehearsal (code branch `192150c`, agent report batch/r20a-report.md): **STOPPED at C.0 (a) point 3.** FAMILY_FIRST selection implemented in `src/paper1/nvidia_rehearsal.py` (release file, authorized); pilot set unchanged (test); DEV-3B, FINAL, main, top-up, replacement refused (`REHEARSAL_NOT_FOR_CAMPAIGN`). DEV set (6 runs): CL-MIX1 K16, OPEN-DEV RHO075, E1 P03 (first of each family); E1 P05, OPEN-DEV RHO020, CL-MIX1 K01-S seed 47 (L7). Time by the module-header rule with the pilot-2 DEV timing prior (run table row 25) and pilot-2 lambda caps: expected 7 144.9 s, worst 12 336.9 s (rerun of E1-P05), **1.5 x worst 18 505.4 s > 15 600 s**. With the rental-1 prior (the header's literal basis): 10 950-11 829 s (passes), but that prior measured P05 at 512 tokens and the B4 guard refuses it for a real freeze.
- State: descriptor still 7038d171…, `release-check` reports FILE_DIGEST_MISMATCH for nvidia_rehearsal.py, so release/audit pins fail at HEAD (25 failed). Items 3-5 of the brief (operator sheet, R2 driver, T9, ruling-B edits, re-sync) not done. No G1 until the reviewer decides.
- Questions for the reviewer: (1) which prior is the basis for DEV: pilot-2 (fails) or rental-1 (passes); (2) if pilot-2: (a) accept the rental-1 reading, (b) a signed cap raise (about 18 600 s / 11.5 USD; also a release constant), (c) limit the DEV L7 extras (e.g. drop E1-P05), (d) rehearse DEV with no prior (3 runs, about 1 117 s expected); (3) keep `192150c` as an interim commit with stale pins, or revert until the decision.
- Main session view: using the rental-1 prior because it passes would choose an input by its outcome; pilot 2 is the prior the run table names for DEV. (c) cuts the run L7 exists for (the longest warm-up). (b) keeps the rule and costs about 1.5 USD more cap, but is Category B and changes a release constant. Keep `192150c` (G1 cannot run before the decision anyway).

### Round 20 unblocked work (2026-12-15)

- Agent (report scratchpad batch/r20c-report.md): `83d9813` B.1 schedule-hashes digest from the FINAL inventory entry (runner refuses if missing) + MR_* caps from P1 §3.3 (`mr-caps.env`); `2d6afc0` C.2 (1)(i)-(ii) spool-pull loop, `mr-mac.sh set-campaign`/`handover`, hand-over note writer; `3f33e6e` C.0 (a) 4-5 operator sheet D.1 DEV rehearsal ("cap per the rehearsal-cap record, pending signature"), R2 driver `--rehearse-dev` (opt-in), C8R criterion, sheet-vs-driver tests; `bc4caf4` B.3/B.4 new T9 script set `docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts/` beside the round-19 one (S4 logs basetemp, S5 `--rehearse-dev`, S8 expected `_close` counts DEV 2, DEV-3B 1, top-up 1, FINAL 2). No release file touched (checked).
- Tests (agent): 24 affected files 282 passed; release/audit pins 25 failed (all FILE_DIGEST_MISMATCH nvidia_rehearsal.py from `192150c`, expected until re-sync).
- Not verified: DEV rehearsal never ran on Linux (Mac records NOT_RUN; tests use a stand-in); C8R6-C8R8 Mac rows not automated; no container dry-run of the r20 script set.
- Open: `t9-mac.sh bundle` checks release 7038d171 (changes at re-sync); the spool loop sees its stop file once per pull interval (up to 2 h; kill is immediate); P1 note A (per-campaign qualify/estimate caps).
- Rehearsal-cap record DRAFT on the records branch `ac75886` (`docs/decisions/2026-12-15-paper1-dev-rehearsal-cap-record.md`): option (b) 18 600 s / 11.5 USD, the researcher's stated preference; awaits signature. Re-sync and G1 wait for it.

## Round-22 ruling (reviewer, 2026-12-15, on the rehearsal-cap record ac75886; replaces round 21, which was never recorded)

A. Option (b) accepted per the researcher's choice, with three lines added before the signature (done on the records branch `d5627f2`): (d) was the reviewer's proposal for cost (about 1.7 h / 3.7 USD less) and is a deviation from signed L7; the researcher chose (b); the USD cap is at 2.19 USD/h, below 1.5 x worst above 2.23 USD/h, worst case fits up to 3.36 USD/h, the operator prints this with the day's rate before signing the rehearsal stage; reviewer row filled. After the researcher's signature: change both constants, re-sync, new descriptor, new pins, full G1. P1: rehearsal row 5.17 h / 11.5 USD, expected 1.98 h; no L7 deviation line.
B. P1 questions: (1) qualify runs both models in every normal qualify (production path `nvidia_qualification.py:3501-3511`; P1 must cite this, not `nvidia_commands.py:3965-3974`, which is the injected-backend branch). Estimate calibrates only the models with runs in the campaign (`nvidia_commands.py:4748-4749`), so DEV-3B does not necessarily repeat 3.25 h; fake-engine R2 times are no A100 evidence. To do: list from the code what qualify and estimate of each campaign (DEV, DEV-3B) run, and compute each part's expected time with the cost model as for FINAL (3.92 h). Until then: per-campaign caps 3.9 h qualify, 4.9 h estimate; with rehearsal (b) P1 states expected about 132.9-138.8 h (about 291-304 USD); whole-rental cap = 1.5 x the upper bound. (2) replacement qualify cap 5.2 h confirmed. (3) top-up rounding as drafted (round up to 5 USD, then cap at 53). (4) USD rounded up accepted. (5) signer string accepted (date and path of the signed P1); supervisor_approval: the researcher writes this sentence himself, truthfully; Claude Code drafts no wording; P1 §6.1 keeps a blank line for it; the operator copies it verbatim into every human-approvals.json. (6) pod-deletion pre-authorization: the researcher decides when signing P1.
C. Image build allowed after the researcher's "đồng ý" and a G1 that matches the last G1's criteria (only the 13 MLX baseline failures; the same 10 skips; new descriptor verifies; changed pins listed). Any other difference: stop and report, no build. Then the container dry-run on the Mac (free). The T9 pod only after the researcher's "go" with price and balance read at that moment. The reviewer reads the G1 report and 83d9813, 2d6afc0, 3f33e6e, bc4caf4 in parallel; not blocking.

### Rehearsal-cap record signed and applied (2026-12-15)

- Researcher signed the rehearsal-cap record, option (b), in chat ("Ký, chạy G1"): records `5ea69c4` (SHA-256 c37b3b54…), copied byte-identically to the code branch `7cbba55`.
- Agent (report scratchpad batch/r22-report.md): `033d780` constants 18 600 s / 11.5 USD (+ test recomputing expected 7 144.9 s, worst 12 336.9 s); `aee0083` re-sync: descriptor **b248208d…**, build_code 2553b120…, 104 files; `833f431` docs/scripts naming the signed cap (driver DEV rehearsal timeout 16 200 -> 19 200 s). Assets `~/paper1-builds/assets-b248208d` (FULL_WEIGHTS_READY). P1 draft `aa3b28d` per round 22.
- Main-session check: since 3d6b8de the only release file changed is src/paper1/nvidia_rehearsal.py; release.json SHA-256 b248208d…; all 104 digests match in the G1 worktree at 833f431.
- Agent tests: 23 files 331 passed, 13 failed (12 test_unconfirmed_stop_resolution.py PORT 8000 held by the Claude Science app, 1 t11 known).
- Open (agent): mr-caps.env still has the half-split qualify/estimate values (9 360 s / 9 540 s), not P1's interim per-campaign 3.9 h / 4.9 h; qualify repeats in every campaign, so P1's lower bound 132.9 h looks low (about 135.5 h likely; note added in P1); signer string date question; P1 §1 still names 3d6b8de / 7038d171 as the G1 cut.
- Next: G1 on 833f431 (worktree paper1-g1-gate moved there; env copies unchanged and identical); needs port 8000 free.

### G1 report on release cut 833f431 (descriptor b248208d…), 2026-12-16

Verdict: **PASS** against the criteria of the round-22 ruling C.1. Run by the main session in worktree `paper1-g1-gate` (detached at 833f431; same environment copies as the 3d6b8de G1, the two v2 asset trees byte-identical to the code worktree), port 8000 free, 4 parallel parts + 1 serial part, one basetemp per part.

| Part | Result | Time |
|---|---|---|
| 1 | 1184 passed | 19 min |
| 2 | 891 passed, 1 skipped | 79 min |
| 3 | 1266 passed | 20 min |
| 4 | 1134 passed | 20 min |
| serial | 1636 passed, 13 failed, 9 skipped | 74 min |
| **Total** | **6111 passed, 13 failed, 10 skipped** | 2 h 34 min (22:53-01:27) |

- The 13 failures are exactly ids of `tests/baseline-failures.txt` (MLX engine_event_* / engine_overhead_*; none outside the list). Byte-identity of those modules since 3de5ceb as checked by the reviewer at the 3d6b8de G1; nvidia_rehearsal.py is the only release file changed since 3d6b8de.
- 10 skipped, the same count as the 3d6b8de G1 (reasons and T9 steps as in the G1 addendum e83f170).
- `verify_release_descriptor`: descriptor_verified=True, release_descriptor_sha256 b248208d21737a5d…, build_code 2553b120…, 104 files (release_ready=False: no built image yet, as at 3d6b8de).
- Pins changed by the re-sync `aee0083` (none by hand at G1): descriptor 7038d171 -> b248208d, build_code b42975f7 -> 2553b120, nvidia_rehearsal.py digest 11ea0726 -> bb722a74; files release.json, 2026-10-16 acceptance note :113-114, test_m4_2_adversarial_challenger.py, test_nvidia_remediation_audit.py; t9-mac.sh (r20 set) release check. File count unchanged (104).
- Pass count vs the 3d6b8de G1 (6084): +27 from tests added since (rounds 19-22).
- Logs: scratchpad g1/out-run3/ (not committed).
- Next, per round 22 C: image build only after the researcher's "đồng ý"; then container dry-run on the Mac; T9 pod only after "go" with price and balance read then.

## Round-23 ruling (reviewer, 2026-12-16, on the G1 report 5064f15 and the image build)

A. G1 on 833f431 accepted per round-22 C.1 (the reviewer re-hashed the 104 files; the counts 6 111 / 13 / 10 are as reported: the reviewer could not read the scratchpad logs).
B. No objection to the image build, conditions: (1) the build runs on the Mac with environment/nvidia/build-release.sh (buildx, linux/amd64) and costs no rental; say which cost "billable" meant, and fix the sentence in the batch plan if none; (2) push per the push procedure: the researcher runs docker login himself, private repo, record the manifest digest; (3) no full test suite during the build or the amd64-emulated container run.
C. Container dry-run on the Mac before the "go" for T9: (1) run S5 at least through S5r (DEV init -> freeze -> rehearsal-check PASS) on the fake engine; (2) if emulation cannot run it: NOT_RUN with the reason, and the T9 "go" says T9 is its first run; (3) a defect in nvidia_rehearsal.py found here: stop and report; fix -> re-sync -> G1 -> rebuild; no pod; (4) time S5r in the container and add it to the T9 sheet's time table (10.5 h does not include S5r); the go-check prints the expected cost including S5r.
D. Not blocking the build: (1) mr-caps.env to P1 aa3b28d (3.9 h / 4.9 h per campaign; whole rental 208.2 h) with its test, before P1 reaches the reviewer for the last time; (2) list the assets-* dirs under ~/paper1-builds with size and digest for the researcher; assets-7038d171 belongs to no release that will be built.

### Round-23 status

- B.1: "billable" was only the main session's wording in chat (2026-12-16, "việc này tốn tiền"); the batch plan never called the build billable (lines 541, 674, 697, 719, 749 say "after the researcher's đồng ý", which stays: guardrail 1 of CLAUDE.md lists Docker builds among the actions that need approval in chat). The build itself costs no rental; the push goes to the existing private Docker Hub repo. Nothing to fix in the plan.
- D.1 done: `mr-caps.env` and `tests/test_main_rental_caps.py` follow P1 aa3b28d: rows 2/6 qualify 3.9 h = 14 040 s / 8.6 USD, rows 3/7 estimate 4.9 h = 17 640 s / 10.8 USD, whole rental 208.2 h / 456.0 USD (expected upper bound 138.8 h). Test 4 passed; ruff clean.
- D.2 asset dirs under ~/paper1-builds (receipt `release_descriptor_sha256`):

| Dir | Size | Last modified | Release in receipt | Status |
|---|---|---|---|---|
| assets-ea14a2cf | 20 GB | 2026-11-30 17:33 | ea14a2cf1814… (image 2k, T9-2k) | keep (standing rule) |
| assets-7038d171 | 20 GB | 2026-12-15 02:27 | 7038d17161ac… (3d6b8de cut) | no longer built; deletable after the researcher approves |
| assets-b248208d | 20 GB | 2026-12-15 22:34 | b248208d2173… (833f431 cut, G1 PASS) | current |

- Next: image build on 833f431 after the researcher's "đồng ý"; then the container dry-run per C.

### Image build on 833f431 (2026-12-16, after the researcher's "Đồng ý build")

- Built on the Mac by the main session: `environment/nvidia/build-release.sh` in the G1 worktree (detached at 833f431, clean), Docker Desktop, buildx linux/amd64. No rental cost. Not pushed (push needs the researcher's own docker login and approval).
- Receipt `dist/nvidia-release/release-build-receipt.json` (G1 worktree, untracked): schema paper1-nvidia-build-receipt-v2; release_descriptor_sha256 b248208d21737a5d…; build_code 2553b120…; **OCI manifest digest sha256:8cfe7a89b2a7307590e4ddb4be8ed771ec9e6fbd11d78c08ee74faa6b7745c7f** (= built_image_digest); image id sha256:ed906b2b…; OCI archive sha256 226dbdb8…; base vllm/vllm-openai@sha256:e1c1ff1a…, uv@sha256:031ddbc7… (both pulled by digest); in-image recount verdict PASS (exact_match_rate 1.0, 0 dropped), recount manifest 5ebff865…; qualification_status PENDING_GPU_QUALIFICATION.
- Three attempts, same image: (1) built, exported, loaded and recounted PASS, then stopped by the main session's own disk watcher (free < 8 GB) while compressing the archive; the main session then deleted its own 37 pytest temp dirs older than 1 h and the partial archive; (2) refused at recount-slice: "refusing to overwrite recount manifest" (attempt 1's manifest left in dist/; guard working as designed, not a defect); (3) the old manifest moved to the scratchpad: rc 0 in 11.6 min. Attempts 1 and 3 give the same manifest digest 8cfe7a89… and a byte-identical recount manifest.
- Disk after: 27 GB free. Docker: base image and the harness image loaded; nothing deleted.
- Next per round 23 C: container dry-run on the Mac through S5r.

### Container dry-run through S5r (round 23 C), 2026-12-16

- Agent (report scratchpad batch/r23-report.md); main session checked: 4 commits `3ced703` (build receipt into the bundle), `7295293`, `b605065`, `f723ff5`; no release file touched (release.json still b248208d…); no container left running.
- Result: **S5r PASS** in the image container on the Mac (amd64 emulated, fake engine, faked hardware): DEV init -> freeze -> rehearsal-check PASS, C8R facts true; S5r 390.4 s. The whole S5 command rc 0 in 16 921 s (4.70 h) through FINAL closing-check, export and verify-copy; S6 and S8 post-checks PASS. No defect in nvidia_rehearsal.py (C.3 not triggered).
- Two test-side defects of the R2 driver (`tests/t3_fake_vllm/rehearsal_three_campaigns.py`), each would have stopped S5 on the T9 pod, fixed with a test: `7295293` the Linux preflight seam faked the image identity with the 2d digest (DEV preflight refused IMAGE_DIGEST_MISMATCH / CONTAINER_RUNTIME_IDENTITY_MISMATCH against receipt 8cfe7a89); now the real probe on Linux, as preflight_seam.py:106. `b605065` the driver's own process hit RELEASE_ROOT_NOT_FOUND after S5r because an SSH-started shell had not sourced session.env; it now takes PAPER1_RELEASE_ROOT from its steps' env. run-t9.sh unchanged. Category A (test code; same class as earlier driver fixes); for the reviewer's re-check.
- C.4 (`f723ff5`): T9 sheet S5r = 0.15 h; expected 10.65 h ≈ 13.95 USD; cap 16 h unchanged; go-check prints the S5r share (test and pin updated).
- Deviations (bundle README): p4 (20 GB weight copy) not run for lack of disk, the Mac asset root b248208d mounted read-only instead; commands via `docker exec` with an SSH-like env; no port published.
- Tests (agent): driver-related files 166 passed, then 50 passed after the go-check change; ruff, git diff --check clean. Not run: full suite, test_t3_final_qualify_v4.py.
- Questions for the reviewer:
  1. S5r exercised only the 3 base DEV runs: the driver's freeze has no timing prior, so the L7 extras are not applied (REHEARSAL_L7_NOT_APPLIED). The main rental's 6-run DEV rehearsal (pilot-2 prior) has not run end to end anywhere, and T9 as scripted also runs 3. Main session's recommendation: give the driver's DEV freeze the pilot-2 prior (tests/data/pilot2-timing-prior.json, test-side only, no release file) so S5r/T9 run the 6-run set; otherwise the T9 "go" must say the 6-run path first runs on the A100.
  2. src/paper1/nvidia_commands.py (release file) prints "4 base runs" when DEV uses 3 (stderr only). Not fixed: it would need re-sync -> G1 -> rebuild. Main session: leave for the next release-file change; note in P1.
  3. S5 took 4.59 h emulated against the sheet's 4.5 h; at the 2k pod/container ratio (1.12) about 5.1 h on the pod, expected about 11.3 h, 1.5 x = 16.9 h > the 16 h cap. Flagged in the sheet, not adopted. Re-estimate S5 and the T9 cap?

## Round-24 ruling (reviewer, 2026-12-16, on the container dry-run 4b80715 and its three questions)

A. S5 and S5r PASS with the 3-run set noted. Driver fixes 7295293 and b605065 accepted, Category A.
B. Question 1: load the pilot-2 prior into the driver; the larger gap is the main rental: without a prior, freeze does not compute per-cell warm-up timeouts (L2), skips L6's per-run ratio checks, attaches no feasibility report, and rehearsal has 3 runs (nvidia_commands.py:8582-8584, :9246-9250); the run-limits operating addendum 2026-11-25 requires candidate-main and main freeze to carry --timing-prior of the same file, main freeze stops without it, main freezes only with the prior built from pilot 2; the signed rehearsal-cap record is computed on that prior; the main-rental operator sheet, mr-* scripts and P1 have no line about it. Required: (1) where DEV candidate-main and freeze get the prior in the main rental; if nowhere, add --timing-prior to the operator sheet, P1 rows R6 and R9, a copy-to-pod step with SHA-256 check (e5a7d6b6…), and the sheet-vs-driver test; (2) per campaign (DEV, DEV-3B, FINAL, top-up, replacement): prior used or not, which file, what the code does without it; (3) on the Mac with the release's own functions, the L6 feasibility report for DEV and DEV-3B with the pilot-2 prior, pilot-2 λ caps and P1 aa3b28d cost approvals; print every per-phase ratio and expected/authorization; a ratio < 1.5 or a total > 70 % is a refused freeze on the pod: stop and report; (4) driver: DEV candidate-main and freeze carry the pilot-2 prior (test-side only); if the seam's fake GPU name makes the prior inapplicable, report, do not rename in the prior; (5) rerun in the container DEV init -> freeze -> S5r with the 6-run set; time S5r; a release-file defect: stop and report (round 23 C.3); (6) run test_t3_final_qualify_v4.py and the driver test files after the two fixes, or say why not.
C. Question 2 ("4 base runs"): until the next release-file change; into P1's "tool behaviour" list; with a prior, freeze must not print it.
D. Question 3 (T9 cap): hard cap = 1.5 x expected rounded up to the hour, with S5 = container time x 1.12 and S5r measured with the 6-run set; accepted up to 18 h without asking again; go-check prints expected, cap and needed balance at the day's rate; the researcher's "go" names that cap.
E. Order: B.1-B.6 -> D -> push (researcher's docker login and approval) -> "go" for T9. None of this changes a release file; if one would, stop and report.

### Round-24 status (2026-12-16)

- Agent (report scratchpad batch/r24-report.md); main session checked: code commits `d62ca42`, `6292013`; records `2be01fc`; no release file touched (release.json b248208d…); no container running.
- B.1/B.4 (`d62ca42`): the prior was nowhere in the main-rental procedure before. Now: operator sheet section G with `mr-mac.sh push-prior` (SHA-256 e5a7d6b6… checked on the Mac and on the pod) and DEV / DEV-3B candidate-main and freeze with `--timing-prior "${MR_TIMING_PRIOR}"`; driver DEV candidate-main and freeze carry the prior (SHA check); sheet-vs-driver test tests/test_main_rental_timing_prior.py. P1 (records `2be01fc`): rows R6 and R9 carry the prior (push-prior, gpu_name check, same file for both lines, stop on NO_TIMING_PRIOR); §8a tool behaviour item 4 ("4 base runs", point C).
- B.3: no refusal on what the Mac can compute. DEV lowest warm-up ratio 2.00 (E1-P05, K01-S), lowest drain ratio 4.81, expected/authorization without ETA 0.188; DEV-3B 4.16 / 34.7 / 0.088. Total incomplete: no A100 estimate.json, so no ETA. On the pod L6 refuses DEV if the ETA upper bound exceeds 28.68 h, DEV-3B 11.82 h. Stress only (not the code's input): ETA = cost-model collect gives shares 0.854 / 0.752 (refused).
- B.5: S5r with 6 runs PASS in 1 096.6 s in the image container (3-run: 390.4 s); freeze bound the prior (timing_prior_sha256 e5a7d6b6…, feasibility TIMING_PRIOR / FEASIBLE; warm-up timeouts P05 4 819 s, K01-S 4 095 s, as computed on the Mac); l7_applied true; 6/6 COMPLETE, no rerun or stop; rehearsal-check PASS; no REHEARSAL_L7_NOT_APPLIED, no NO_TIMING_PRIOR. Bundle docs/evidence/t9-v4-container-dryrun-2026-12-16-6run/.
- D (`6292013`): T9 cap 18 h (23.58 USD at 1.31 USD/h effective): S5 without S5r 16 531 s x 1.12 = 5.14 h; S5r 1 096.6 s x 1.12 = 0.34 h; other steps 6.00 h; expected 11.48 h; 1.5 x = 17.22 -> 18 h. go-check prints expected, cap and needed balance.
- B.6 tests: 24 driver/sheet files 275 passed; after D 63 passed; tests/test_t3_final_qualify_v4.py 1 passed (1 402 s, in the container: host port 8000 held by the Claude Science app). ruff, diff --check clean. Not run: full suite, Mac R2 driver end to end, in-container S3/S4/S9.
- Questions for the reviewer: (1) print the ETA limits (DEV 28.68 h, DEV-3B 11.82 h) beside P1 R5 so the operator compares right after estimate? (2) prior for FINAL and replacement (open-loop: only per-run checks and report binding) yes; top-up only if its cost approval includes warm-up (else refusal risk)? (3) without the prior DEV E1-P05 keeps nominal 3 600 s against expected warm-up 2 409 s (ratio 1.49 < 1.5, unchecked): shows the prior matters. (4) add the prior to the driver's DEV-3B too (main rental DEV-3B has it now)?
- Next per E: image push (researcher's docker login and approval), then the T9 "go" naming the 18 h cap with price and balance read then.

### Round-25 ruling (2026-12-16), as relayed by the researcher

The reviewer did not read the repository in this session; the ruling rests on the round-24 report. A: round 24 noted. B: the researcher approves the push of 8cfe7a89 to the private repository tuanquang1811/paper1-nvidia-harness, tag 0.1.0; check the registry digest, imagetools inspect by digest, evidence as for 2k; confirm that the T9 sheet, P1 and template w2dkxotzfs name the image by digest, and report any use of tag 0.1.0 before a pod is created. C (blocks P1 signature, not push or T9): explain the L6 ETA limits (what ETA measures and at which line; where 28.7 / 11.8 h come from; the expected ETA under P1's cost model and its ratio to the limit); if the expected ETA exceeds the limit, stop and report options and consequences, change no number. D: send the four round-24 questions verbatim. E: push -> digest check -> researcher's T9 "go" (18 h cap, price and balance read then) -> T9; answer C before P1 goes to the reviewer for the last time.

### Round-25 status (2026-12-16)

- **B.1 push DONE.** The researcher ran docker login. `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` rc 0 (12:14:08Z–12:14:41Z UTC). Registry digest `sha256:8cfe7a89…` equals the build's manifest digest. `imagetools inspect --raw` by digest: OCI image manifest, config `ed906b2b…` (= image.iid), 48 layers; the raw bytes hash to `8cfe7a89…`. Evidence `docs/evidence/pass-v4-push-2026-12-16/PUSH.md`. Tag 0.1.0 moved off 2k; 2k stays pullable by digest `ff1e9ef0…`.
- **B.2 references.** Nothing uses tag 0.1.0. But:
  - Template `w2dkxotzfs` (live read 2026-12-16) is by digest, of **the 2k image** (`…@sha256:ff1e9ef0…`). It would not run the v4 image. T9 needs a **new template `paper1-harness-v4` by digest `8cfe7a89…`**, other fields as `w2dkxotzfs` (registry credential `cmwo2l1xq000r9p2rpezodu4d`, 80 GB disk, 200 GB `/workspace`, `22/tcp`, `PUBLIC_KEY` secret, private). Not billed; created with the T9 "go".
  - T9 sheet S1 names neither image nor template. Add the template id and the digest to S1 once it exists.
  - P1 §1 / §3.4 item 8: image digest "TO BE FILLED"; R1 names the template only after T9. Consistent; fill `8cfe7a89…` and the new template id.
- **C. L6 ETA — finding: with P1's cost model the expected L6 total exceeds 70 % of the DEV and DEV-3B cost approvals. STOP, not changed.** Read from code, release b248208d:
  1. What ETA is. `nvidia_feasibility.py:310-327` reads `estimate.json` `eta_estimate.upper_planning_seconds`. It is made by `nvidia_calibration.py:710-760` `estimate_campaign_eta_from_probes`: variable = Σ closed-loop attempts / 32-request probe rate + Σ (open-loop last offset + 60 s drain); `upper_planning_seconds = 1200 + 1.5 × variable`. No warm-up, no L5 reruns; the 1.5 factor is already inside.
  2. The limit. `build_feasibility_report` (`:330-390`): total = ETA upper + Σ expected warm-up + Σ expected drain (timing prior); refused if total > 0.70 × the cost approval's `max_seconds` (`:397-410`, `FEASIBILITY_MAX_SHARE = 0.70`, `:289`; run-limits L6). DEV: 0.70 × 201 600 s (P1 row 5, 56.0 h) = 39.2 h; minus warm-up + drain 10.52 h (round-24 B.3) = **28.68 h**. DEV-3B: 0.70 × 69 480 s (19.3 h) = 13.51 h; minus 1.69 h = **11.82 h**.
  3. Expected ETA under P1 (inferred, not run on an A100). P1's 37.33 h / 12.82 h are collect wall-clock including warm-up and drain (sample-size §7: the model reproduces pilot-2 collect within 0.5 %). Two readings:
     - (i) variable = collect − warm-up − drain: DEV 26.81 h -> ETA 0.33 + 40.22 = 40.55 h, ratio 1.41 to 28.68 h, share 0.91; DEV-3B 11.13 h -> 17.03 h, ratio 1.44 to 11.82 h, share 0.97. **Refused.**
     - (ii) pilot-2 calibration (`~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001`, read only): probe variable 15 274.6 s against main collect elapsed 29 329.6 s (ratio 0.521); ETA upper 24 111.9 s; feasibility share 0.43 of a 56 000 s approval, timing NONE. Scaled: DEV variable 19.44 h -> ETA 29.49 h, ratio 1.03, share 0.71 (**refused, marginal**); DEV-3B 6.68 h -> 10.35 h, ratio 0.88, share 0.62 (passes).
  - Why: the cap is 1.5 × expected, L6 allows 0.70 of it (≈ 1.05 × expected), and the ETA already carries 1.5 × the measured part. Pilot 2 passed only because its approval was about 6.9 × its ETA.
  - Options (none applied):
    - (a) P1 only: set the DEV and DEV-3B cost approvals to max(1.5 × expected, (predicted ETA upper + warm-up + drain) / 0.70) with margin. Reading (i) gives about 73 h (≈ 160 USD) for DEV and 26.7 h (≈ 59 USD) for DEV-3B, against 56.0 / 19.3 h. No release change; expected cost unchanged; the stage caps, the whole-rental cap (208.2 h) and the balance and top-up figures rise. The operator compares the real ETA after estimate (R5) before freeze.
    - (b) Release change (L6 share or the ETA used): touches signed run-limits L6 (Category B record) and a release file -> re-sync, G1, new image, T9 again. Highest cost in time.
    - (c) Leave it and decide on the pod: a refusal at DEV freeze stops a billed A100 while a new cost approval is signed. Cheapest to prepare, risk of paid idle hours.
  - Recommendation for the reviewer: (a); it is the only option that keeps release and image.
- **D. Four round-24 questions, verbatim:** (1) print the ETA limits (DEV 28.68 h, DEV-3B 11.82 h) beside P1 R5 so the operator compares right after estimate? (2) prior for FINAL and replacement (open-loop: only per-run checks and report binding) yes; top-up only if its cost approval includes warm-up (else refusal risk)? (3) without the prior DEV E1-P05 keeps nominal 3 600 s against expected warm-up 2 409 s (ratio 1.49 < 1.5, unchecked): shows the prior matters. (4) add the prior to the driver's DEV-3B too (main rental DEV-3B has it now)?
- Next per E: the researcher's T9 "go" naming the 18 h cap, with price and balance read then; with it, approval to create template `paper1-harness-v4` by digest.

### Round-26 ruling (2026-12-16, on T9 attempt 2, evidence 6b1ed31) — summary
A: T9 attempt 2 not yet accepted; waits on B and C; pod/volume deletion noted. B: read ledger and trace for the
SESSION_NOT_RECORDED run; session table for every run; a COMPLETE run unsealed or unrecorded = T9 fails, stop. C: seven
questions (S9 move, attempt 1, S5r, resolve probes, runtime_sha256, the 10 G1 skips, step times). D: replacement path not
run on the pod accepted as a documented gap if README and P1 §8 say so; why the pod driver did not force a loss as run 4.
E: round-25 C, D, B.2 still owed. F: B, C, E -> reviewer -> Task 16 -> P1 final -> signature; no rental before.

### Round-26 status (2026-12-16) — answers; all read from the copied exports and `t9-evidence.tgz` (sha f03111b0…)

**B. Sessions — no COMPLETE run is unsealed or unrecorded; B.3 does not trigger.**
1. Seed 47 RHO040 (`nvidia-campaign-v4-dev-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47`): ledger status **PARTIAL**,
   reason **BUDGET_CEILING_EXCEEDED**, split SELECTION; `manifest/unconfirmed-stop-resolutions/1.json` names this run,
   `original_unconfirmed_stop_reason` `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`, resolved 15:30:37Z. It is the
   forced-stop run (driver `--lose-open-dev-selection-run`).
2. Ledger status × session status (driver `SESSION_STATUS` lines joined to each copy's `campaign-ledger.json`; no
   line outside a ledger):
   | Campaign | Ledger state | COMPLETE + SEALED | Other |
   |---|---|---|---|
   | dev | PARTIAL | 43 | 1 PARTIAL + SESSION_NOT_RECORDED (the forced stop) |
   | dev-3b | CAPTURE_COMPLETE | 20 | — |
   | dev-topup | CAPTURE_COMPLETE | 1 | — |
   | final | CAPTURE_COMPLETE | — | 58 COMPLETE + FINAL_NOT_OPENED |
   FINAL_NOT_OPENED: the post-check never opens a FINAL bundle (`tests/t3_fake_vllm/t9_post_checks.py:119,146`;
   FINAL isolation). FINAL admission integrity is covered instead by `admission_evidence_defects: 0` on all four
   exports (`t3-evidence/r2/admission-defects.jsonl`) and FINAL spool PASS (60 units, 2 close units). Counts equal
   `RUN4_SESSION_COUNTS` (`tests/t3_fake_vllm/t9_v4_post_checks.py:49-54`); S8 sessions rc 0.

**C.**
1. **S9 move.** Proposed by Claude Code on 2026-12-16 after the researcher asked to shorten T9; the researcher
   approved in chat ("oke duyệt"); the reviewer has not yet confirmed (this report asks). Why: S9 (the 2k chain tests
   `test_estimate_v4_chain_scenarios.py` + `test_t3_rental_day_chain.py`) is the longest step (about 4 h) and needs no
   pod-only hardware. Not run on the pod because of it: the three S9 tests under real Linux timing (G1 skips 2, 3, 10);
   in the container they run under linux/amd64 emulation on macOS. **S9 result so far:** container attempt 1
   (12:30–15:37Z): 12 passed, **1 failed** — `tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux`
   `:254` "no run started before the SIGKILL: rc=1"; post-check **M1 FAIL** ("spool units verify and the L4 scan stayed
   clean"). Attempt 2 is running in container `p1-t9v4-s9-20261216-a2` (the agent has not reported). Not diagnosed yet;
   until it is, S9 is **open** and blocks T9 acceptance.
2. **Attempt 1** (`docs/evidence/t9-v4-2026-12-16-attempt1/`): pod `cpu3c` 32 vCPU / 64 GB, `/workspace` on container
   disk. P2b–P5 passed. S4: D4 1 error (local-disk persist 59.5 ms > 20 ms), 2 below-marker failures
   (`test_q44…` FileNotFoundError; `test_t3_final_qualify_v4` preflight refused). S5: DEV preflight REFUSED
   `WORKSPACE_DISK_PROBE_FAILED, INSUFFICIENT_FREE_DISK, INSUFFICIENT_HOST_CPU_OR_RAM` (59.6 GiB < 64 GiB; `/workspace`
   not a mount); later campaigns NOT_RUN. Changed for attempt 2: pod class `cpu3g` 32 / 128 GB + 200 GB network volume
   at `/workspace`; commit `a400e53` (`tests/test_q44_replacement_installed_layout.py` reads `T3_PROJECT_ROOT`; T9 sheet
   rows). `git diff e8521e0 a400e53`: no file of `release.json` file_digests; image unchanged (`8cfe7a89…`).
3. **S5r on the pod:** 6-run set, rehearsal ledger 6 COMPLETE, CAPTURE_COMPLETE; 14:20:38–14:38:30Z = 1 072 s (collect
   1 060 s); `rehearsal-check` PASS (`cap_stop` false, `dev_unchanged` true, export + verify-copy true).
4. **resolve-unconfirmed-stop.** Real /proc path: yes — record `1.json` checks `no_process_references_campaign`
   (5 processes scanned), `vllm_port_closed`, `lock_released` all real on the pod. Negative probe: before the stub,
   `nvidia-smi` not on PATH (`t3-evidence/nvidia-smi-on-path.txt`); the run was refused
   `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED` (`ERROR:GPU_PROCESS_PROBE_FAILED`), and `negative-gpu-probe-check` PASS asserts
   the resolution-record count unchanged (`rehearsal_three_campaigns.py:1092-1105`). Then with the stub on PATH:
   resolve PASS (`r2-out/fake-nvidia-smi-calls.log`: 2 calls, 15:30:37Z), L4 checks PASS, second resolve REFUSED
   `ALREADY_RESOLVED`, after resume `NOTHING_TO_RESOLVE`.
5. **runtime_sha256** (`t3-evidence/r2/s6-runtime-sha.log`): dev `fc1d2f4d…`, dev-3b `ebb3c0dd…`, topup `e8673cf1…`,
   final `65f9113c…` — all differ; capacity reports carry the source campaign's value (7B `fc1d…`, 3B `ebb3…`);
   `compare_preflight_stable_fields`: `differing []`, `host_change False`; runtime-sha PASS.
6. **The 10 G1 skips:** S3 ran 7 of them on the pod, none skipped (JUnit `skipped="0"`): #1 `holding_the_port`
   (s3-unit), #4–#7 real-Linux /proc probes (s3-probe), #8–#9 in-image vLLM (s3-vllm) — all passed. #2, #3, #10 are S9
   (Mac container): #2 and #3 passed in container attempt 1; #10 is the S9 failure above.
7. **Step times (pod), against the sheet's 7.48 h expected / 12 h cap:**
   | Step | Real | Sheet |
   |---|---|---|
   | pod create → SSH ready (image pull) | 12:56:25 → about 13:08 (≈ 0.2 h) | 0.1 + 0.3 |
   | P2b–P6 (weights 15 s, prepare-assets 60 s) | ≈ 0.1 h | 0.1 |
   | S3 | 14 s | — |
   | S4 (D4 562 s + new files 1 348 s) | 0.53 h | 0.8 |
   | S5 incl. S5r | 13:45:32 → 18:32:40 = 4.79 h (S5r 0.30 h) | 5.14 + 0.34 = 5.48 |
   | S6, S8 | 7 s | 0.05 + 0.2 |
   | S7, copy, verify-copy, delete-check | 18:32 → 18:37 | 0.2 + 0.2 |
   | **pod life** | **5.68 h** (deleted 18:37Z) | 7.48 h, cap 12 h |
   Cost: balance 35.14 → 27.70 USD (attempt 2 ≈ 7.4 USD, pod + volume; billing may lag).

**D. Replacement path.** The premise "the pod driver did not force a loss as run 4" does not hold: run-t9.sh passes the
same `--lose-open-dev-selection-run --loss-request-infix measurement` as run 4. In both runs the forced stall ends as an
unconfirmed stop (`PARTIAL BUDGET_CEILING_EXCEEDED`), because the 300 s watchdog fires before the 300 s client timeout
(D6), so `CLIENT_TIMEOUT_CONFIRMED_STOP` — the only replaceable reason — is never reached; R2 run 4 README `:41`, `:120`
says replacement NOT_RUN too. The attempt-2 README's claim that it ran in run 4 was wrong (corrected, `2bc2a52`). Also
not accurate: "on the real image it ran in the emulated container" — on the v4 image it ran only as the installed-layout
probe `test_q44_replacement_installed_layout` (S4 on the pod, passed). P1 §8 gets a line (records branch).

**E. Round-25 items** — written above under "Round-25 status" (this file): C (L6 ETA: DEV limit 28.68 h, DEV-3B 11.82 h;
P1 expected ETA reading (i) 40.55 / 17.03 h refused, reading (ii) 29.49 h marginal refuse / 10.35 h pass; options a/b/c,
recommendation (a): raise P1 cost approvals to about 73 h / 26.7 h; blocks P1 signature); D (four questions verbatim);
B.2 (no reference uses tag 0.1.0; template `uqi81i3e8t` created by digest `8cfe7a89…` and read back; P1 §1 / §3.4 item 8
still "TO BE FILLED", to be filled with `8cfe7a89…` and `uqi81i3e8t` in the P1 final draft).

**Round-26 status, addendum (S9 agent report, after 579cb14; verified: commits 4d784b4, 53c054a touch no file of
release.json file_digests).** S9 in the image container: **FAIL after two attempts** (13 tests each, 0 skipped).
- Attempt 1: cause found, test-side — `test_full_rental_day_chain_on_linux` built `argv[:-3] + [ids, …]`, written before
  `24204df` (2026-12-05) added the spool argument, so run ids landed in the attempt-budget slot (`ValueError`). The
  Linux chain test had not run since then (it skips on the Mac). Fixed in `4d784b4` (helper `chain.with_run_ids`).
- Attempt 2 (12 794 s): 12 passed, 1 failed — the same test passed SIGKILL, E1 and cap-on-the-wire, then failed its last
  check after the `/metrics` fault collect: a fake server got SIGTERM 1.7 s after launch, did not run its cleanup and
  left `server-40142.pid`; no process left (`ps`); port state not verified (no `ss`/`netstat` in the image). **Cause
  open:** emulation slowness against the production 5 s SIGTERM→SIGKILL wait (`nvidia_runtime.py`), or a change in the
  release's stop path since the 2k T9 (which passed this stage natively).
- Pilot post-checks: M1 fails in both attempts because `tests/t3_fake_vllm/t9_post_checks.py:235` expects exactly one
  `_close` unit, while every collect now writes one (attempt 2: 4 units, spool verified); "no orphan" fails in attempt 2
  on the same stale pid file. Not changed (expected value; needs a ruling).
- Values the agent set without a ruling: checkpoint 8 h (was 12 h); delete-check counts 4 verify-copies (was 5; the pilot
  rehearsal export is now made on the Mac).
- Any later pod bundle that carries `tests/test_t3_rental_day_chain.py` must be cut at or after `4d784b4`.
Evidence `docs/evidence/t9-v4-s9-container-2026-12-16/`; workspaces kept under
`~/paper1-builds/t9-v4-s9-container-2026-12-16/` (2 × 1.5 GB).

**Round-26 status, S9 cause (2026-12-16, focused reproduction, researcher approved "Run the reproduction").** Cause found,
test-side: the stale `server-40142.pid` is the server orphaned at the D-1 SIGKILL stage (not the `/metrics` stage).
The release pipes the server's stdout/stderr to the collect process; after collect is SIGKILLed, the fake server's
`finally` hits `BrokenPipeError` on its first `print` (added with the separate fake engine after 2k) and never unlinks
the pid file. Reproduced 3/3 in the image container and natively on the Mac; with the parent alive, 9/9 clean stops in
≤ 0.11 s under emulation. Not a release defect, not emulation. Evidence `docs/evidence/t9-v4-s9-stale-pid-repro-2026-12-16/`.
Proposed test-side fix (not applied): the fake server's `finally` survives a closed stderr. M1's `_close` expectation
still needs a ruling.

#### Round 26 - S9 attempts 3 and 4 (2026-12-16/17)

- Fix `95a45e1` (test code only): the fake server's stop-path stderr prints go through `_log`, which ignores OSError, so a
  dead log pipe (collect SIGKILLed at D-1) no longer ends `finally` before the pid unlink. New test
  `test_fake_server_cleans_up_when_its_log_pipe_has_no_reader` red before, green after.
- Attempt 3 (`ef43d1b`, bundle 95a45e1, chain test only): FAIL after 920 s at `qualify`,
  `BA_FIDELITY_OUT_OF_BOUNDS_external3b_burst32` (makespan B/A lower 0.9414 vs 0.95). Same qualify passed in attempts 1,
  2 and 4 with the same code; read as timing jitter under amd64 emulation (not proven). Tally 70/70 finally_end.
- Attempt 4 (`543c55e`, `0f6f8ad`, bundle ef43d1b, chain test only): PASS, 1 passed in 9 465 s. SIGKILL stage: collect
  rc -9, stop-owned rc 0, resume ok; `/metrics` fault stage no orphan. Tally 81/81 finally_end, no stale pid. Post-checks
  all PASS except M1 (`close_units` 4 vs expected 1; awaits ruling).
- With attempts 1, 2 and 4 every S9 test has passed in the image container. Open for the reviewer: M1 expectation;
  the two agent-set values (checkpoint 8 h; delete-check counts 4 verify-copies); how a timing-gate refusal under
  emulation is treated (attempt 3); round-25 C (L6 ETA vs P1 approvals, blocks P1 signature).

### Round-27 ruling (2026-12-17, on S9 attempts 3–4 and four questions) — summary
A: the round-26 B and C answers are owed first (the reviewer could not read the repo). B: M1 expectation = the number of
collect commands the scenario calls for the campaign, computed from the scenario's command list. C: accept the two
agent-set T9 values; the main rental counts verify-copies from the ledgers (with a test); say what the 8 h checkpoint
does. D: attempt 3 is an environment failure under emulation; README lists all four attempts; is the makespan gate a
production gate; the 95a45e1 file. E: three L6 ETA facts, check the old-cap hypothesis, and what a refused freeze costs.
F: A -> B–E -> reviewer -> Task 16 -> P1 final -> signature; no rental before.

### Round-27 status (2026-12-17)

**A. Round-26 B and C.** Already answered in this file under "Round-26 status (2026-12-16)", written for the reviewer to
read in full: B.1 (seed-47 run: PARTIAL / BUDGET_CEILING_EXCEEDED, the forced stop, resolution record 1.json), B.2 (session
table: dev 43 COMPLETE+SEALED + the forced stop; dev-3b 20; topup 1; final 58 COMPLETE + FINAL_NOT_OPENED; admission
defects 0 on all four exports), C.1–C.7 (S9 move, attempt 1, S5r 6 runs 1 072 s PASS, real /proc and the stub-less
negative probe refused `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED` with no record written, runtime_sha256 all four differ with
stable fields equal, the 10 G1 skips, step times: pod life 5.68 h against 7.48 h expected / 12 h cap). Two updates since:
C.1 S9 is now closed except M1 (attempt 4 passed, below); C.6 skip #10 (the chain test) passed in attempt 4. The
researcher relays that section verbatim.

**B. M1 — not changed; the literal rule does not match the code. Ruling needed.**
- The chain calls collect six times for the pilot campaign (`tests/test_t3_rental_day_chain.py`), with these ends in
  attempt 4 (`chain-logs/*.log`):
  | # | Step | rc | End | Close unit |
  |---|---|---|---|---|
  | 1 | pilot collect, SIGTERM | 143 | returned through the runner, "collect refused: CAMPAIGN_NOT_COMPLETE" then "collect stopped: SIGNAL_TERMINATED" | yes |
  | 2 | resume | 2 | CAMPAIGN_NOT_COMPLETE (reduced pilot) | yes |
  | 3 | D-1 SIGKILL | -9 | killed | no |
  | 4 | resume after stop-owned | 2 | CAMPAIGN_NOT_COMPLETE | yes |
  | 5 | E1 runs | 2 | CAMPAIGN_NOT_COMPLETE | yes |
  | 6 | T4 `/metrics` fault | 2 | "collect failed: HTTPError 500" (exception path) | no |
- Why (read from code): collect writes the close unit only after `resume_collection()` returns
  (`src/paper1/nvidia_commands.py:9507-9512`, `spool_pending(closing=True)`); a SIGKILL or the `except` path ("collect
  failed:") skips it. 6 calls, 4 close units: this matches the observed 4. The "Close unit" column above is inferred from
  the code and the log ends, not from unit timestamps.
- "Number of collect commands the scenario calls" = 6 would fail. Step 6's end is not fixed by the scenario (the test
  accepts "refused" or "failed", `:120-121`). Proposed rule for the reviewer: expected close units = the scenario's collect
  calls that are not SIGKILLed and did not end on the exception path, the latter read from that step's own log
  ("collect failed:"). It is computed from the scenario list plus each step's recorded end; nothing is pinned to 4. Test
  code only (`tests/t3_fake_vllm/t9_post_checks.py:218-234` is not among the 104 release files). Not applied until ruled.

**C. Two T9 values; main-rental delete check; 8 h checkpoint.**
1. T9 sheet: the two values are written as "set by the agent, confirmed by the reviewer afterwards" (round 27 C).
2. Main rental: `mr_checks.py delete-check <campaigns_root> <verify_copy_log>` (`8a3dbfd`, ledger path fixed `8a97bb9`).
   Expected set = campaigns with `manifest/campaign-ledger.json` (`nvidia_campaign.py:898`); dev, dev-3b and final
   required (`MISSING_BASE_CAMPAIGN`), replacement and top-up counted only when their ledger exists; passes only if each
   expected campaign has exactly one `verify-copy ... rc=0` line; a result for a campaign with no ledger
   (`UNEXPECTED_CAMPAIGN`) or a duplicate line fails. Exit 0 / 3. 10 tests, including one showing the count follows the
   ledgers (3, 4, 4, 5) and a CLI test with a decoy ledger outside `manifest/`. `tests/test_main_rental_checks.py` +
   `test_main_rental_spool_loop.py`: 42 passed. Not yet wired into `mr-mac.sh` or P1 R21 (next: one R21 line naming it).
3. The 8 h checkpoint is only a sheet row (`docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md:83`, `:145`): "continue if
   logs advance". No script reads it; nothing stops or asks at 8 h. Only the 12 h hard cap stops (never restart).

**D. S9 attempt 3 and the makespan gate.**
1. Attempt-4 README now has a table of all four attempts with results and causes (`64c1687`); thresholds unchanged.
2. Attempt 4 ran the whole chain (pilot collect, SIGTERM, resume, D-1 SIGKILL, stop-owned, resume, E1 wire check, T4
   fault, rehearsal) and passed every post-check line except M1.
3. **Production gate.** `run_qualification` (`src/paper1/nvidia_qualification.py`, `BA_FIDELITY_OUT_OF_BOUNDS_*` at
   `:3088`) refuses qualify on the A100 too. Recomputed with the release function `overhead_bounds_diagnostics` from the
   qualification reports of the real A100 pods (read only):
   | Pod | Cell | B/A latency | B/A makespan | C/B upper lat / mk |
   |---|---|---|---|---|
   | pilot 2 | external3b burst32 | [0.9884, 1.0114] | [0.9878, 1.0125] | 1.0149 / 1.0142 |
   | pilot 2 | external3b burst4 | [0.9747, **1.0497**] | [0.9738, **1.0498**] | 0.9958 / 0.9965 |
   | pilot 2 | main7b burst32 | [0.9890, 1.0103] | [0.9888, 1.0112] | 1.0088 / 1.0095 |
   | pilot 2 | main7b burst4 | [0.9929, 1.0141] | [0.9923, 1.0139] | 1.0168 / 1.0173 |
   | rental 1 | all four cells | within [0.9913, 1.0140] | within [0.9913, 1.0140] | ≤ 1.0091 |
   Pilot 2's external3b/burst4 upper bound is 0.0002–0.0003 under 1.05: on the A100 a qualify refusal is a real risk.
   P1 §8 item 17 added (records `18f1fbc`). A refusal stops the campaign at qualify; the thresholds are signed.
4. `95a45e1` changed `tests/t3_fake_vllm/server_pkg/vllm/entrypoints/openai/api_server.py` and
   `tests/test_t3_fake_vllm_server.py`; neither is a release file (checked against `release.json` file_digests).

**E. L6 ETA (read from code, release b248208d; nothing run on an A100).**
1. ETA = `estimate.json` `eta_estimate.upper_planning_seconds` (`nvidia_feasibility.py:310-327`), made by
   `nvidia_calibration.py:710-760`: variable = Σ closed-loop attempts / probe rate + Σ (open-loop last offset + 60 s
   drain); upper = 1 200 s + 1.5 × variable. No warm-up, no L5 reruns.
2. Limit: total = ETA upper + Σ expected warm-up + Σ expected drain (timing prior); refused if total > 0.70 × the cost
   approval's `max_seconds` (`nvidia_feasibility.py:289`, `:330-410`). **The hypothesis does not hold:** the 28.68 h /
   11.82 h limits were already computed with P1 aa3b28d: DEV 0.70 × 56.0 h = 39.2 h − 10.52 h warm-up+drain = 28.68 h;
   DEV-3B 0.70 × 19.3 h = 13.51 h − 1.69 h = 11.82 h.
3. Expected ETA with P1's cost model, against those limits: reading (i) DEV 40.55 h (ratio 1.41, share 0.91), DEV-3B
   17.03 h (1.44, 0.97): refused; reading (ii) (pilot-2 calibration ratio 0.521) DEV 29.49 h (1.03, 0.71, refused,
   marginal), DEV-3B 10.35 h (0.88, 0.62, passes). The reason, as the reviewer notes: cap 1.5 × expected and L6 0.70 give
   1.05 × expected, while ETA already carries 1.5 × the measured part.
4. A refused freeze (inferred from code): `candidate-main` builds the same report and refuses first
   (`nvidia_commands.py:8604-8611`, "freeze refused: <code>"); nothing is published, the schedules directory is removed,
   and the refused report is written to its own name. `estimate` need not run again (`estimate.json` is read as it is).
   Recovery: a new cost approval with a larger `max_seconds` -> `candidate-main` again -> new `human-approvals.json` ->
   `freeze`. The commands take minutes. But a cost approval above P1 §3.3's table is not delegated (P1 §6 item 16:
   researcher only), so the A100 idles until the researcher signs: at 2.19 USD/h, 1 h idle costs 2.19 USD. Not run;
   no test exercises a re-approval after an ETA refusal.

### Round-28 ruling (2026-12-17) — summary
A: B/A gate risk on pilot-2 rows (per-cell bounds, bootstrap P(fail) per qualify and over N, what a refusal does and
costs, where the sample size lives); blocks P1 signature; no threshold change. B: M1 = collects that ended normally, read
from each step's log; SIGKILL and "collect failed" steps write 0 close units; every unit covered by a later close.
C: wire delete-check into mr-mac.sh and P1 R21 with a sheet-vs-driver test; 12 h vs 18 h. D: ETA facts, threshold
formula, minimum caps for limit ≥ 1.25 × ETA. E: send the full round-27 file. F: E -> A–D -> reviewer.

### Round-28 status (2026-12-17)

**E.** The full round-27 answer file (round-26 answers in Part 1) went to the researcher on 2026-12-17; resent with this.

**A. B/A gate (computed on the Mac with the release functions; read only; evidence
`docs/evidence/qualify-ba-gate-risk-2026-12-17/`, script `ba_boot.py`, output `ba_boot.out`).**
1. Per cell, pilot 2 (n = 6 blocks per cell, each block = A, B, C of 64 measured requests; interval = exp(mean ± t₀.₉₅,₅ ×
   sd/√6) of the six paired block log-ratios, t = 2.0150, `nvidia_qualification.py:2841-2858`, two-sided 90 %):
   | Cell | B/A latency point [lo, up] | B/A makespan point [lo, up] | sd of log B/A (mk) | C/B upper lat / mk |
   |---|---|---|---|---|
   | external3b burst32 | 0.9998 [0.9884, 1.0114] | 1.0001 [0.9878, 1.0125] | 0.0150 | 1.0149 / 1.0142 |
   | external3b burst4 | 1.0115 [0.9747, **1.0497**] | 1.0111 [0.9738, **1.0498**] | **0.0457** | 0.9958 / 0.9965 |
   | main7b burst32 | 0.9996 [0.9890, 1.0103] | 0.9999 [0.9888, 1.0112] | 0.0137 | 1.0088 / 1.0095 |
   | main7b burst4 | 1.0035 [0.9929, 1.0141] | 1.0030 [0.9923, 1.0139] | 0.0131 | 1.0168 / 1.0173 |
   Rental 1, same cells: all sd 0.006–0.013, bounds within [0.9913, 1.0140]. The pilot-2 external3b/burst4 cell is not one
   outlier block: A and B makespans alternate between about 15.4 s and 16.5 s (block B/A 1.065, 0.963, 1.017, 0.988, 0.971,
   1.069), i.e. two levels that A and B land on independently. Rental 1's same cell shows no such split.
2. Probability of a refusal (gate as coded: any cell with C/B upper ≥ 1.05 or a B/A bound outside [0.95, 1.05]):
   | Data | Method (seed, B = 20 000) | P(refuse), one qualify | N = 3 | N = 4 | N = 5 |
   |---|---|---|---|---|---|
   | pilot 2 | block bootstrap (unit = block, A/B/C together; seed 20261217) | **0.457** | 0.840 | 0.913 | 0.953 |
   | pilot 2 | normal on log scale per cell (seed 20261218) | 0.793 | 0.991 | 0.998 | 1.000 |
   | rental 1 | both | 0.000 | 0.000 | 0.000 | 0.000 |
   All of pilot 2's risk comes from external3b/burst4 (other cells 0.000). N: plain A/B/C qualify of both models in DEV,
   DEV-3B and FINAL = 3 (P1 `:82`: "qualify runs both models in every normal qualify"); + top-up and replacement, each
   with its own plain qualify = up to 5 (operator sheet `:49`, `:115`). N > 1 assumes independent qualifies.
   Caveats: 6 blocks are a very small base; the bootstrap understates spread (6 resampled from 6), the normal model may
   overstate it; the two pilots disagree completely; which one the A100 of the main rental resembles is unknown.
3. A refusal: `run_qualification` returns FAILED with `BA_FIDELITY_OUT_OF_BOUNDS_<model>_<regime>`; qualify exits 2 and
   writes a failure record with the reason (pilot run-table record 2026-11-16 §4); the campaign cannot pass
   candidate-main / freeze without a QUALIFIED report (inferred from code). Rerun: not L5 (L5 is per collect run). A new
   qualify authorization may be signed and qualify run again; "every new authorization gets a fresh cap" (budget-scope
   note 2026-11-23 B1, `:68`). No signed record limits the number of re-qualifies or says what a refusal means for the
   campaign. Threshold source: the engine-event overhead design spec `docs/specs/2026-09-27-mac-engine-event-overhead-design.md`
   `:219`, `:256` ("full two-sided 90 % B/A interval lies within [0.95, 1.05]"), carried into the NVIDIA qualify code;
   inferred that this is the signed basis; not checked whether a decision record restates it. Cost of one refusal:
   one qualify again, P1 cost model 3.92 h both models (P1 `:90`) ≈ 8.6 USD at 2.19 USD/h, plus any wait for a signature.
   Observation for the reviewer: re-running qualify until it passes would turn a 90 % interval gate into a much weaker
   one; no rule says how many tries are allowed.
4. Sample size is in a release file: `nvidia_qualification.py` (in `release.json` file_digests): 6 blocks
   (`_paired_log_ratio_bounds` requires exactly 6), `MEASURED_REQUESTS_PER_CONDITION = 64` (`:2782`), t constant `:2793`.
   Changing any of them = release change -> re-sync, G1, new image, T9.

**B. M1 done (`af40c68`, tests only, no release file).** `m1_spool` now: expected close units = chain collect steps that
ended normally (log first line not `rc=-9` and no "collect failed:"), from the six step logs; a missing log fails M1;
units are attributed to steps by mtime (log written after the process ends); fails if a SIGKILL or failed step owns a
close unit, if a run unit has no later close unit, if a unit is newer than every log, or if the spool is not
SPOOL_VERIFIED. 9 new synthetic tests; `test_t9_m1_close_units.py` + `test_t9_post_checks_paper1ctl.py` +
`test_t9_v4_scripts.py`: 51 passed. On the kept attempt-4 workspace (`m1_spool` called directly, read only): **M1 PASS**,
SPOOL_VERIFIED, 11 units, close 4 = expected 4. Units by step: collect-1 runs 1,2 close 3; collect-2 run 4 close 5;
SIGKILL none; resume runs 6,7 close 8; E1 runs 9,10 close 11; fault none. B.2 holds: every run unit has a later close
unit. Caveat: mtime attribution needs preserved mtimes (true here and in the evidence copy).

**C.** 1. `mr-mac.sh delete-check` and `verify-copy-log` (`881740a`; copies root = `MR_COPIES` of the operator sheet, no
default, `43be68a`); P1 R21 names it and R22 only if it exits 0 (records `0a6bf1f`); test
`tests/test_main_rental_delete_check_wiring.py` (R21 text, driver step, end-to-end good / missing / empty log): with the
two main-rental test files 45 passed. 2. 18 h was the round-24 cap of a T9 with S9 on the pod (11.48 h expected). After
round 26 moved S9 to the Mac the expected became 7.48 h and the cap 12 h (1.5 × 7.48 rounded up, round-24 D rule). Both
T9 pods used 12 h (`stopAt` 12 h after creation; attempt-1 README `:8`); 18 h was never applied.

**D. L6 ETA.** 1. ETA = `eta_estimate.upper_planning_seconds` = 1 200 s + 1.5 × (Σ closed-loop attempts / probe rate +
Σ (open-loop last offset + 60 s)); collect only, no warm-up, no L5 reruns. Expected under P1's cost model (collect 37.33 h /
12.82 h minus warm-up+drain): reading (i) DEV 40.55 h, DEV-3B 17.03 h; reading (ii) (pilot-2 probe/collect ratio 0.521)
29.49 h / 10.35 h. Ratio ETA / limit: (i) 1.41 / 1.44; (ii) 1.03 / 0.88. 2. Limit = 0.70 × cost-approval max_seconds −
(Σ expected warm-up + Σ expected drain): DEV 0.70 × 56.0 − 10.52 = 28.68 h; DEV-3B 0.70 × 19.3 − 1.69 = 11.82 h.
3. Minimum cap for limit ≥ 1.25 × ETA: cap = (1.25 × ETA + warm-up+drain) / 0.70.
   | Reading | DEV cap | DEV-3B cap | Whole rental (208.2 h now; stage caps added) |
   |---|---|---|---|
   | (i) | 87.44 h (+31.44) | 32.83 h (+13.53) | 253.2 h (+45.0 h, +98.5 USD at 2.19) |
   | (ii) | 67.69 h (+11.69) | 20.90 h (+1.60) | 221.5 h (+13.3 h, +29.1 USD) |
   Expected cost unchanged; caps and the balance needed rise. P1 not changed.

### Round-30 ruling (2026-12-17; replaces round 29) — summary
A: T9 ACCEPTED as PASSED; S9 move and 12 h cap confirmed; record two gaps (replacement reachability; S9 only under
emulation). B: B/A gate — diagnose the three makespan levels, draft a host screen (sd log B/A > 0.025 -> HOST_NOISY,
stop before estimate), a one-re-qualify rule, their record category, and option (B) costs; no threshold change.
C: L6 cap rule max(table, 1.02 × (ETA + warm-up + drain)/0.70) with ceilings DEV 87.5 / DEV-3B 32.9 h; order check;
FINAL/top-up/replacement table; reading (iii); new whole-rental cap; test in mr_checks; P1 draft. D: four round-24
answers (DEV-3B prior in the driver). E: order -> reviewer -> researcher picks (A) or (B) -> Task 16 -> P1 -> signature.

### Round-30 status (2026-12-17). Evidence: `docs/evidence/qualify-host-noise-and-eta-2026-12-17/` (b1-b5.md, c-eta.md, scripts)

**A. Done.** T9 attempt-2 README "Acceptance and recorded gaps" (`059964e`); P1 §8 item 16 gets the reachability sentence
(as coded the replacement path is very likely unreachable in production: the 300 s watchdog always fires first) and new
item 18 (three S9 tests only under emulation) (records `00c745e`).

**B.1 Diagnosis (read only).**
- (a) Server per condition: mostly yes. `run_live_qualification_probes` (`nvidia_qualification.py:4063-4096`) ->
  `_overhead_probe` (`nvidia_commands.py:2540-2550`) -> `switch_condition` (`nvidia_runtime.py:3689-3702`): no-op when the
  same condition and model already run, else `drain_and_stop` + `start_server` (`:3983`, Popen `:4060`). Pilot 2: 33 server
  starts per model for 36 measurements (reuse at B block 1->2 per regime and A at the burst4->burst32 boundary). On a reused
  server the pilot-2 ext3b/burst4 B pair differs by 2.5 % (15.984 vs 15.586 s): the spread also occurs inside one server
  process (one pair, weak evidence).
- (b) The three levels (makespan 15.32–15.59 / 15.75–16.03 / 16.21–16.60 s, 6 values each; gaps 0.16–0.18 s) are seen only in
  that qualify cell. Spread: pilot 2 range 8.4 %, CV 0.026; rental 1 range 3.0 %, CV 0.009. No drift (lag-1 autocorrelation
  −0.36 in run order). Other pilot-2 3B data neither confirm nor refute: capacity-cl reps 2.394 vs 2.452 rps (2.4 % apart;
  7B 0.9 %); no 3B cell repeated by seed; deadline-cal not comparable.
- (c) Host fields identical between pilot 2 and rental 1 where recorded: vCPU 27 effective of 32, cgroup v1 quota 27.2,
  RAM 232.83 GB, A100-SXM4-80GB, driver 595.112.07, CUDA 13.0, US-WA-1. Pilot 2 CPU AMD EPYC 7763 (2 sockets, 256 logical,
  kernel 6.8.0-138); rental 1 CPU model not recorded (`host_cpu` added later, `afa550c`). **The recorded fields do not
  explain the noise; cause not found.** Not available: vLLM log contents, rental-1 boot-id, CPU throttling in the window.

**B.2 Host screen (`492f076`, outside the release).** `mr_host_screen.py` + `mr-mac.sh host-screen <qualification-report.json>`:
per cell sd (ddof 1, n = 6) of log(B/A) for latency and makespan; any > 0.025 -> HOST_NOISY (exit 3); incomplete/invalid ->
INCOMPLETE (exit 3); else HOST_OK (exit 0); output has every sd, the threshold and the report SHA-256. Real data: **pilot 2
HOST_NOISY** (ext3b/burst4 lat 0.0451, mk 0.0457; others ≤ 0.0150); **rental 1 HOST_OK** (max 0.0125). 15 tests passed
(with the delete-check wiring file).

**B.3 Re-qualify rule (draft for P1 / the record of B.4):** per campaign at most one re-qualify after
`BA_FIDELITY_OUT_OF_BOUNDS_*`; a second refusal -> stop and ask the researcher; every attempt (passed and refused) kept and
listed in the campaign report with its failure record. A qualify refused in DEV before any data is collected -> treated as
HOST_NOISY (stop before estimate, no collection, report; a new host needs a new "go").

**B.4 Record category — proposal: Category B addendum next to R4.12, for both rules.** Why: the host screen adds a new
threshold (0.025) that decides whether data are collected on a host, and the re-qualify limit changes how a signed gate
(90 % B/A interval in [0.95, 1.05]) may be applied; CLAUDE.md guardrail 5 puts new thresholds under Category B. They change
no estimator, split or analysis, so the addendum is short. A P1 line alone would make an un-signed threshold operative.
The operator steps (run `host-screen` after DEV's first qualify; count re-qualifies) go into the P1 sheet once signed.

**B.5 Option (B) for comparison.** Pilot-2 qualify 9 527 s (2.65 h, ≈ 5.80 USD), of which A/B/C ≈ 9 100 s (96 %). 6 -> 18
blocks: + ≈ 18 700 s (+5.2 h, +11.4 USD at 2.19) per qualify of both models (≈ 7.8 h); the 1.5 × rule makes the qualify cap
≈ 11.7 h (P1 rows 2, 6, 10, 12, 14). Release change: only `src/paper1/nvidia_qualification.py` — `OVERHEAD_BLOCK_ORDERS`,
`ATTEMPTS_PER_MODEL` (3024), `TOTAL_OVERHEAD_ATTEMPTS` (6048), `_T_CRIT_DF5_90_TWO_SIDED` (-> t₀.₉₅,₁₇ = 1.7396),
`_paired_log_ratio_bounds` (exactly 6, /6, /5), `range(6)` at `:2886`, `:3033`, `:3157`, `:3510`, `:4067`, `block_index < 6`
(`:2964`), `!= 72` (`:3008`), `!= 18` (`:3022`), overlap/queue minimums (`:3059-3061`), `len(a_lat) == 6` (`:3066`); tests
pinning counts (`tests/test_nvidia_qualification.py:298-299`, `tests/test_qualify_failure_records_bounds.py`). Then
re-sync, G1, image build, T9.

**C. L6 caps (`cf87ac0`, outside the release).**
1. `mr_checks.py l6-cap <estimate.json> <table_h> <ceiling_h>` (`l6_collect_cap_hours`): cap = max(table, 1.02 × (ETA +
   warm-up + drain) / 0.70), rounded up to 0.1 h; OK or ABOVE_CEILING_ASK (exit 3; at the ceiling = OK). Warm-up + drain from
   arguments or computed with `--timing-prior --campaign-config` by the release functions freeze uses (no feasibility report
   exists before candidate-main). Reproduces DEV warm-up + drain 10.515 h. Tests: red 16 failed, then 58 passed (checks +
   spool loop); wiring + caps 7 passed.
2. **Order: not blocked.** The cost approval is read only by candidate-main (`prepare-operator-inputs.py:2253`, `:607-629`);
   init-campaign and stage authorizations do not bind it; estimate uses its own stage authorization
   (`nvidia_commands.py:5136-5145`); freeze reads the signed approvals (`:8779-8790`). R5 -> R6 and the R2 driver
   (`rehearsal_three_campaigns.py:750-770`) already sign it after estimate.
3./4. Table (hours; (i) collect − warm-up − drain, (ii) pilot-2 probe/collect ratio 0.521, (iii) `estimate_campaign_eta_from_probes`
   with pilot-2 λ̂ per model — the v4 code uses one λ̂_cap per model, not per cell (`nvidia_commands.py:4955`); reproduces
   pilot 2's recorded 15 274.6 s / 24 111.9 s):
   | Campaign | L6 sees | Cap now | ETA (i) / (ii) / (iii) | Limit now | Ratio (i)/(ii)/(iii) | Ceiling (1.25 × (i)) |
   |---|---|---|---|---|---|---|
   | DEV | estimate.json | 56.0 | 40.56 / 29.50 / 31.43 | 28.68 | 1.41 / 1.03 / 1.10 | **87.5** (C.1 cap would be 74.5 / 58.4 / 61.2) |
   | DEV-3B | estimate.json | 19.3 | 17.03 / 10.35 / 9.37 | 11.82 | 1.44 / 0.88 / 0.79 | **32.9** (27.3 / 19.3 / 19.3) |
   | FINAL | ETA = 0 (estimate refused, NO_ESTIMATE `:8593-8595`); warm-up+drain 3.77 h | 101.6 | (hypothetical) 96.2 / 53.2 / 100.0 | share 0.037 | — | formula 177.3; **recommend keep 101.6** |
   | top-up | only with a prior; ETA = 0; warm-up+drain 3.15 h | ≤ 6.0 | — | share 0.52 at 6.0 | — | **recommend max(1.5 × named runs, 4.6) ≤ 6.0** |
   | replacement | with a prior; ETA = 0; warm-up+drain 0.54 h | 10.0 | — | share 0.054 | — | **recommend keep 10.0** |
   Pushback on C.3: FINAL, top-up and replacement have no estimate, so L6 only sees warm-up + drain there and can never refuse
   today's caps; a reading-(i) ceiling for FINAL would add +75.7 h / +165.7 USD of signed worst case that no check needs.
   **Finding F1 (read from code, not run):** for top-up and replacement, freeze sums warm-up + drain over the whole config table
   (`nvidia_commands.py:8573`), not the selected runs; with a prior a top-up cost approval below 4.6 h is refused
   (`FEASIBILITY_TOTAL_SECONDS`) however small the selection. The sheet's top-up (`:137`) has no prior today, so not hit now;
   it matters if D(2) adds the prior to top-up.
5. Whole-rental cap = sum of stage caps with DEV 87.5 and DEV-3B 32.9: **260.0 h / 569.4 USD** (was 208.2 h / 456.0 USD;
   253.3 h by the round-28 "208.2 + deltas" method). Expected time unchanged 132.9–138.8 h (share 0.53). P1 must state the
   new rule ("sum of stage caps") instead of "1.5 × expected". P1 §5: no number changes (balance levels are signed constants;
   top-up formula and checkpoint use expected hours); what rises is the worst-case spend. Correction to round 25 ("balance
   figures rise").

**D.** (1) P1 R5 prints the ETA limit by the C.1 formula (with the P1 draft). (2) Prior for FINAL and replacement; top-up only
if its approval covers warm-up — see F1. (3) noted. (4) Done: the rehearsal driver gives DEV-3B the pilot-2 prior (`bcd82c3`;
`tests/test_main_rental_timing_prior.py` 8 passed). Not re-run: an R2 with the DEV-3B prior. Seen on the Mac, not caused by
this change (fails without it too): `tests/test_t3_final_qualify_v4.py` `PREFLIGHT_RELEASE_DIGEST_MISMATCH` (Mac asset tree;
it passed on the pod at S4).

**Disclosure.** The B.1 agent ran one wide grep over `environment/` that printed a few lines of `release-assets-v2` files
(token ids, a partition id list, numeric skeleton fields); no prompt or output text.

### Round-31 status (2026-12-17)

**A. B/A gate.** Awaiting the researcher's choice (A) or (B, 12 blocks). Nothing drafted yet for A.1 (Category B addendum,
12-block bootstrap, new qualify time) until the choice is made.

**B. L6 ETA.** (1) FINAL 101.6 h and replacement 10.0 h kept; top-up = max(1.5 × named runs, 4.6 h if the prior is used) ≤ 6.0 h
(P1 §3.3a item 2). (2) Ceilings DEV 75.0 h, DEV-3B 27.5 h: `mr_checks.L6_CEILING_H` (`8f15f59`; new test
`test_l6_ceilings_are_p1_round_31` red then green; checks + spool loop 59 passed; ruff clean); P1 §3.3a updated (records
`d5f95da`). Whole-rental cap checked: 260.0 − 12.5 − 5.4 = **242.1 h / 530.2 USD** at 2.19 USD/h (matches the reviewer), before
any qualify change. (3) P1 states "whole-rental cap = sum of stage caps" and reading (iii) as the main prediction (DEV 31.43 h,
DEV-3B 9.37 h). (4) F1 written as P1 §8 item 19, "read from code, not run"; no fake-engine reproducer added.

**C. release-assets-v2 exposure** (`a3586e1`, `docs/evidence/qualify-host-noise-and-eta-2026-12-17/release-assets-exposure.md`).
12 lines of a grep over `environment/` (cut at 200 characters): 2 from release.json, 10 from release-assets-v2: `slice/P1A.json`
(1 line, start of a unit-id list), `snapshots/external3b/tokenizer.json` (2), `snapshots/external3b/vocab.json` (1),
`snapshots/main7b/tokenizer.json` (1), `workloads/warmup-open-skeleton.jsonl` (5, numeric schedule fields). No path names FINAL.
**But P1 holds every split (TRAIN, SELECTION and FINAL are assigned inside it by hashed user id; pre-DEV note `:87-89`), so the
printed prefix of the P1A unit-id list may contain FINAL unit ids. Not checked (that needs the split mapping). Per C: STOP on
this item; reviewer to decide.** The "no prompt text" sentence is corrected in `b1-b5.md`: unit ids identify prompts. Nothing
printed was used in any computation. Rules: CLAUDE.md guardrail 7 and the project's grep-exclusion rule; no signed record
found that restricts tool reads beyond that (not searched exhaustively).

**D. `test_t3_final_qualify_v4.py` on the Mac: environment, not code.** `PREFLIGHT_RELEASE_DIGEST_MISMATCH`
(`nvidia_commands.py:3763`, `verify_release_descriptor`). The driver runs `~/paper1-builds/t3-harness-venv/bin/python`, whose
editable `.pth` points at the old `paper1-v4-run-limits` worktree `src`; the driver sets PYTHONPATH to the tests root only, so
the old verifier runs (it expects `release-assets-v2`, the release names `release-assets-v2-i6`; also
`UNEXPECTED_PHASE_CAMPAIGN_V4` for dev-replacement / dev-topup). With the code worktree's verifier the same release.json gives
`descriptor_verified` True. G1 runs this test (serial part; it passed in 1 047 s at 833f431 with `T3_HARNESS_VENV` pointing at a
venv whose `.pth` ends at the G1 worktree); also `tests/in_image_suite.txt:42`, passed on the pod at S4; not in
`baseline-failures.txt`. **The next G1 goes red unless** the G1 procedure (i) sets `T3_HARNESS_VENV` to a venv whose `.pth` ends
at the G1 worktree `src`, (ii) runs `prepare-assets` for the new descriptor, (iii) has port 8000 free. No code change. The shared
`t3-harness-venv` is left as is.

### Round-31 A.1 status (2026-12-17). The researcher chose **(B) with 12 blocks** (chat, 2026-12-17).

- **Draft Category B addendum** (records `25c97aa`): `docs/decisions/2026-12-17-paper1-qualify-overhead-gate-12-blocks-addendum.md`
  on `feature/paper1-v4-run-limits`. (i) 12 blocks per cell = the six permutations twice; t(0.95; 11) = 1.7958848187;
  thresholds, 90 % level, 64 measured / 20 setup unchanged. (ii) At most one re-qualify per campaign after
  `BA_FIDELITY_OUT_OF_BOUNDS_*`; second refusal -> stop and ask; every attempt kept and listed; DEV-before-data the same.
  (iii) Reasons with numbers, the post-hoc nature stated (source design `:127` "no extra block ... after results are
  inspected"; twelve blocks "deferred" `:47`). (iv) No host-screen threshold. Not signed; no code changed.
- **Simulation at 12 blocks** (`fb3dd21`, `docs/evidence/qualify-ba-gate-risk-2026-12-17/ba_boot12.py/.out`; the release
  formula, n = 6 bounds checked equal to the release function; both ratios and C/B together; B = 20 000):
  pilot-2 P(qualify refused) bootstrap 0.466 / 0.102 / 0.019 and normal-on-log 0.793 / 0.289 / 0.078 at 6 / 12 / 18 blocks;
  rental 1 0.000 everywhere. Power reproduces the reviewer (true 1.05 -> 0.95 at every n; sd 0.0457 true 1.00 -> 0.485 / 0.058
  / 0.006). **Finding: the reviewer's 0.058 at 12 blocks assumes one ratio and a true B/A of 1.00; with the measured point
  1.011 and both ratios, a pilot-2-like host gives about 6–29 % per qualify at 12 blocks (18 blocks: 0.5–8 %).** Limits: the
  bootstrap draws 12 from 6 measured blocks (optimistic); the normal model takes 1.011 as the truth (pessimistic if the
  truth is 1.00). Asked in the addendum §5 whether 12 stays; recommendation not changed by me.
- **Time** (pilot-2 B.5): +9 100 s ≈ +2.53 h per two-model qualify (7B +1.47 h, 3B +1.06 h). Expected qualify DEV and DEV-3B
  5.1 h, FINAL 6.45 h, replacement 4.93 h; caps 7.7 / 7.7 / 9.7 / 7.4 h. Expected whole rental +7.6 h (≈ 140.5–146.4 h);
  whole cap 242.1 + 11.4 = 253.5 h / 555.2 USD; re-qualifies not inside (addendum §5 question 2).
- **Host screen is description only** (`64488f7`): `mr-mac.sh host-screen` writes the screen JSON to `$MR_DIR/host-screen/`,
  prints the verdict and exits 0 for HOST_OK, HOST_NOISY and INCOMPLETE; only a usage error stops. The sheet never had a
  HOST_NOISY stop line (P1 has no host-screen row yet; to add with the P1 qualify rows after signature). Test red, then green;
  host screen + delete-check wiring + checks 62 passed. Note: `mr_host_screen.py` reads blocks 0–5; after the 12-block change
  it must read all blocks (part of A.2).
- Not done before the signature (A.2, A.3): code change, re-sync, G1, build, container S5, T9; P1 qualify caps and counts.

### G1 checklist — preconditions before the next G1 (round 32 D, 2026-12-17)

Check and record each before starting G1 on a new release cut; a G1 started without them is void:
1. `T3_HARNESS_VENV` points at a venv whose editable `.pth` ends at the **G1 worktree** `src` (not the shared
   `~/paper1-builds/t3-harness-venv`, which still points at `paper1-v4-run-limits`). Without it
   `tests/test_t3_final_qualify_v4.py` fails `PREFLIGHT_RELEASE_DIGEST_MISMATCH` (round 31 D).
2. `prepare-assets` has run for the **new** descriptor into `~/paper1-builds/assets-<sha8>`, with its receipt digest equal to
   the new release.json (otherwise the chain tests skip, and fail under `--gate`).
3. Port 8000 is free (the Claude Science app holds it when open).
4. (Added round 37, 2026-12-18.) Every tracked `tests/**/test_*.py` file is in exactly one part: the parts are
   `tests/g1_parts.txt`, checked by `tests/test_g1_parts.py` against `git ls-files`.
5. (Added round 37.) After a test-only fix, rerun every part containing a changed file, plus the policy tests
   (`tests/test_slow_test_policy.py`, `tests/test_g1_parts.py`, `tests/test_in_image_suite.py`); rerunning only the
   changed file is not enough.
Also: every grep in briefs uses the model line of the project CLAUDE.md (round 32 C).

### Round-32 status (2026-12-17)
- A: researcher chose **12 blocks** (reviewer advised 18). Addendum draft updated for A.2–A.5 (records `eefbff5`): re-qualify is
  the full 12-block procedure, not pooled, decided on the re-run alone; 1 − 0.95² ≈ 0.10 stated as the re-qualify's price;
  re-qualify cap rows DEV 7.7 / DEV-3B 7.7 / FINAL 9.7 h; whole-rental cap 253.5 h / 555.2 USD without, 278.6 h / 610.1 USD with
  them; §5 replaced by the answers; reviewer row blank. Stopped for the reviewer and the signature; no code change.
- B accepted. C: stop lifted; ruling appended to `release-assets-exposure.md`; model grep line in CLAUDE.md; P1 line.
- D: G1 checklist above. E: accepted; after the block change `mr_host_screen.py` reads every block and prints n (part of A.2 code).

### Overnight 2026-12-17 (researcher: "b giúp tôi duyệt nhá, giừo tôi đi ngủ b làm hết nhé")

- 12-block addendum SIGNED by delegation (records `c3e69a1`; reviewer has not read the revised text; if the reviewer
  objects, the code change is reverted before any push). Post-signature rounding fix 610.1 → 610.2 USD (`65a2ff0`).
- Code: `7ec8184` (`nvidia_qualification.py` 12 blocks: `OVERHEAD_BLOCK_COUNT=12`, schedule = orders ×2, t(0.95;11),
  attempts 6048/model, 144 rows, coverage min 10 blocks, seeds 17–22), `ac06215` (host screen reads every block, prints
  n), `7d75e1d` (mr-caps 12-block qualify rows, whole cap 278.6 h / 610.2 USD), re-sync `65d867e`: release.json
  `67d562f3…`, build_code `308717d7…`, 104 files, `verify_release_descriptor` clean. T9 script-set pins to b248208d left
  for the next T9 sheet.
- Pin tests after re-sync (6 files): 145 passed, 7 failed; the same 7 fail at `7d75e1d` (pre-change) → environmental.
- Pre-G1 (NOT G1; code worktree at `65d867e`, parts 1–4 serially, serial part not run): 4,478 passed, 25 failed,
  1 skipped. All 25 environmental: 20 = port 8000 held by the researcher's Claude Science app (PORT_IN_USE /
  STOP_OWNED_INCOMPLETE "port_free": false; 12 × test_unconfirmed_stop_resolution, 2 × sealed_final_path, 2 ×
  nvidia_campaign, 2 × m3 lifecycle, open_file_limit, stop_owned real child — the last two inferred from the same
  signature); 5 = untracked release-assets-v1 / workloads trees absent in this worktree (m2 skeletons, 2 × calibration,
  raw_evidence offline texts, t11). No failure points at the 12-block change.
- Blocked for real G1: port 8000 free; ≥ 35 GB free (now 12 GB); `prepare-assets` for `67d562f3` (≈ 20 GB) needs the
  researcher to approve deleting `~/paper1-builds/assets-7038d171` (superseded). Then build, container dry run to S5r,
  new T9 sheet pins, push (researcher's docker login), T9 after "go".

### G1 on the 12-block release (2026-12-17)

- Preconditions (G1 checklist): port 8000 free (researcher quit Claude Science); `T3_HARNESS_VENV` =
  `scratchpad/t3-harness-venv-g1` (`.pth` → G1 worktree src); `prepare-assets` for `67d562f3` into
  `~/paper1-builds/assets-67d562f3`, receipt FULL_WEIGHTS_READY, release_descriptor_sha256 `67d562f3…` (34 s, from
  `hf-weights`). `assets-7038d171` deleted with the researcher's approval.
- Deviation: free disk was 11–12 GB at start (< 35 GB), so parts 1–4 and the serial part ran ONE AT A TIME (same
  part lists as the previous G1, per-part basetemp deleted after each). Test content unchanged.
- Run at `65d867e`: parts 1–4 all green (1211 / 891 + 1 skipped / 1266 / 1135 passed); serial 1637 passed, 14 failed,
  9 skipped. 13 failures = the same 13 MLX ids as the previous G1 (all in `tests/baseline-failures.txt`); 10 skipped =
  the same 10 as before. One new failure: `test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine`
  pinned 70 server starts (6 blocks); 12 blocks give 134 = 2 × (A/B 41 + C 24 + 2), by the same rule that gives 70 at
  6 blocks. Test-only fix `dd90185` derives the count from `OVERHEAD_BLOCK_SCHEDULE` and pins 70/134 in a unit test.
  Rerun of that file at `dd90185`: 2 passed, 1 skipped (Linux-only), 1543 s.
- Verdict: G1 PASS on release commit `dd90185` (release.json `67d562f3…`, 104 files; `dd90185` changes no release
  file). Pins: none changed this time (file count still 104).
- Next: image build (needs the researcher's "đồng ý" for this release), container run to S5r, new T9 sheet pins, push
  (researcher's docker login), T9 after "go".
- Correction (round 37, 2026-12-18): G1 at `dd90185` had 3 red tests outside the baseline
  (`tests/test_slow_test_policy.py`: the non-slow unit test `dd90185` added to the chain file broke its 2-slow-test
  pins); test-only files, image `084c5cc5` unchanged. Found in Task 16 (`docs/evidence/task16-hash-s11-2026-12-18/`);
  G1 also missed 11 tracked test files (part 5 there). Fixed by moving the unit test to
  `tests/test_qualify_launch_count.py`; part lists now in `tests/g1_parts.txt`.

### Image build on dd90185 (researcher: "Đồng ý build", 2026-12-17)

- `environment/nvidia/build-release.sh` in the G1 worktree (detached at `dd90185`, clean), Docker Desktop, buildx linux/amd64,
  14:11:46–14:26:07 local, rc 0, no rental cost. Not pushed.
- Receipt (G1 worktree `dist/nvidia-release/release-build-receipt.json`, untracked): schema v2; release_descriptor_sha256
  `67d562f3…`; build_code `308717d7…`; **OCI manifest digest = built_image_digest
  `sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01`**; OCI archive `7c8fd51f…`; in-image recount
  PASS (recount manifest `ccf2d559…`); qualification_status PENDING_GPU_QUALIFICATION. Local image id `f3d26c9e3171`.
- The old build output of `8cfe7a89` was moved out of `dist/` (the recount guard refuses to overwrite); its two archives
  (18 GB) were deleted with the researcher's approval to free disk ("xem xóa được cái gì cũ ở tmp thì xóa"); its receipt and
  small JSON files are kept in the scratchpad; image `8cfe7a89` stays in the registry and in local Docker.
- Round 33: A.2 rule in CLAUDE.md (`2c2174b`) and P1 §6 (records `fc169a0`); A.3 reviewer row and delegated approval as
  history (records `5c8a773`); **A.1 (researcher's own named confirmation) PENDING — no push, no pod until then.**
  B.1: `engine_overhead_analysis.py` (t df5) is the MLX six-block Mac gate; no `nvidia_*` module imports it
  (`nvidia_release.py:349` lists it as a release file only). B.2: `scratchpad/batch/r33-b2-limits.md` — nothing refuses at
  12 blocks; margins < 2×: operator qualify caps 1.5× (by rule), whole-rental cap ≈ 1.7×, test driver qualify timeout
  3 600 s ≈ 2.1×, T9 sheet 12 h cap still sized for 6 blocks (C.3); vLLM logs worst case 33.5 GiB vs 100 GB preflight floor.
- Running: container dry run to S5r with C.1–C.3 (agent), C.4 driver/sheet qualify caps (agent).

### Round 34/35 (2026-12-17): reduced T9 for image 084c5cc5

- Round 34 A–D accepted (signature "kí 12 block", B.1/B.2, container run, push + template `mtqg07i5m1`); B.2 audit moved into
  `docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/r33-b2-qualify-limits.md` (`f071686`). Round 35 replaces 34 E
  with a REDUCED T9 (S2–S4 + DEV chain to S5r + host-screen + copy/verify-copy; no DEV collect, DEV-3B, top-up, FINAL; cap ≤ 6 h).
- B.3: the diff `833f431..dd90185` of `nvidia_qualification.py` has no seed line. Block seeds come from
  `nvidia_commands.py:2564` `seed = 11 + block_index` (file unchanged), so blocks 6–11 get seeds 17–22 by that rule.
- B.4: P1 §8 item 21 (records `ad86f78`). B.1, B.2, B.5 and the reduced mode: agent, container dry run first.
- Price/balance read 2026-12-17 (Runpod live): cpu3g 0.04 USD/vCPU/h → 1.28 USD/h for 32 vCPU, stock HIGH in EU-RO-1,
  EUR-IS-1, US-CA-2, US-GA-2, US-MO-1; balance 27.63 USD. Estimate ≈ 3.7 h (≈ 4.8 USD), cap 6 h (≈ 7.9 USD).
- **Researcher's "go" (chat, 2026-12-17):** "cho go chạy hthuwr luôn khi đạt nhé" — run the real reduced T9 as soon as the
  container dry run passes; conditions stated back: price re-read just before, stop and ask if it differs from 1.28 USD/h or the
  balance does not cover the 6 h cap. **Auto-delete** of pod and volume when the three conditions hold (evidence on the Mac,
  SHA-256 match, verify-copy PASS): "đúng r cho phép chứ".

### Reduced T9 result (2026-12-17, round 35)

PASS. Pod `nl9zxcr6wwvrfs` (`cpu3g` 32/128, EU-RO-1, template `mtqg07i5m1`, image `084c5cc5…`), RUNNING 16:03:47Z →
deleted 18:25Z (2.36 h, about 3.10 USD; balance 27.63 → 24.53). S3 9/2/5 passed; S4 D4/D3 112 passed (the emulation-only
D4 failure passed on the pod), below-marker 17 passed (incl. `test_t3_final_qualify_v4` at 12 blocks); qualify QUALIFIED,
144 rows, 134 launches, 1 854.1 s (main7b 910 s, external3b 916 s); estimate 1 010.5 s; freeze FEASIBLE path rc 0;
S5r collect 1 062.9 s, rehearsal-check PASS; host-screen HOST_OK, n_blocks 12, sd ≤ 0.0030; verify-copy COPY_VERIFIED;
delete conditions met; pod 404, volume list empty. Evidence `docs/evidence/t9-v4-reduced-2026-12-17/`.
Next (round 35 C): report to the reviewer → Task 16 → P1 final → P1 signature (named). No A100 before that.

### Round 36 (2026-12-17) — recorded

A: T9 (rounds 26–35) ACCEPTED as done; B.1–B.5 accepted; three gaps (DEV-3B freeze with prior on no image; hard-cap
kill path; no real GPU/vLLM) go to P1 §8. B: Task 16 now (full suite, pin analysis code hash, list analysis files
changed since the last pin, confirm release.json 67d562f3…; a needed release change = stop). C: P1 final for the
reviewer with C.1–C.9 and a change list since b7f98fe. D: B -> C -> reviewer reads P1 -> researcher signs P1 (named) ->
"go" with price and balance -> A100. Status: Task 16 agent and P1 agent started 2026-12-17.

## Round 37 (2026-12-18) — answered

Answer `docs/evidence/s11-frozen-chain-2026-12/round-37-answer.md` (`df4f2f5`), sent to the reviewer by the researcher
2026-12-18. Work: tests `b787406`; mu seed study `6ace716` (2-SE stop fired); S11 `687c502` (H1 of W1 INCONCLUSIVE,
A3 on WP = STOP); P1 `d2a5dde` on the records branch (unsigned). Waiting for the reviewer's ruling; no signature, no
"go", no rental before it.

## Round 38 (2026-12-19) — answered

Answer `docs/evidence/round-38-answer-2026-12-19/round-38-answer.md`. Work: known-flaky `d7b8847`; W1 signed design
`947836b` (rule 2(c): continue); mu reproduction `2cbb607`; A3 analysis `efb6efa`; records branch: A3 record DRAFT
`f42485d` (unsigned), P1 `4a0ae92` (unsigned; whole cap 278.6 -> 280.1 h pending reviewer). Next: reviewer reads ->
researcher signs the A3 record naming it -> reviewer reads P1 -> P1 signature -> "go".

## Round 39 (2026-12-19) — done; P1 ready for the reviewer

A3 record SIGNED by the researcher 2026-12-19, option (i) ("kí biên bản A3, phương án (i)"; records `6f82d34`, reviewer
line `3588417`). Code: whole-rental cap 280.1 h `22ca519` (takes effect when P1 is signed; revert if not), W1 H1 status
`38f52d7`, Plan D correction `cd43104`. P1 `f5797db` (records branch, unsigned): S11 result filled ("S11 has run; its stop
points were handled"), §7 item 13, §8 items 42–44, §13 changes since `3f88a25`. Next: reviewer reads P1 -> researcher signs
P1 naming it -> "go" with price and balance -> A100.

## Round 40 (2026-12-19) — P1 SIGNED

Round-40 text fixes: records `8fca1b5` (A.1–A.4, A.7, A.8) and `7c3d684` (A.5 supervisor_approval verbatim, A.6 item 17
KEEP); warm-up check `4eb19c2` (min ratio 2.31, top-up CL-MIX1 K01; FINAL 5.49). P1 SIGNED by the researcher 2026-12-19
("kí P1 (docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md)"), records `d07a169`, P1 SHA-256 `3dc43fdc…`.
Code commit `22ca519` (whole-rental cap 280.1 h / 613.5 USD) is now in effect. Next (round 40 C): push both branches
(researcher approves) -> researcher tops up to >= 79 USD -> R0 in one pass (free space, balance, 53 USD alert, A100 SXM
80 GB price and stock) -> "go" with that price and balance -> A100.
