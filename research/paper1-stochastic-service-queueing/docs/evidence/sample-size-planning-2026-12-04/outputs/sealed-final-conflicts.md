<!-- Produced 2026-12-04 by a read-only subagent of this session at 14006f2. Verified by the main session by reading: src/paper1/nvidia_commands.py:6908-6931 (C1) and :7441-7466 (C3); analysis/preregistered/campaign_rows.py:73-82 (open_final_gate). Other rows are as the subagent read them. -->
# Conflict check: decision (e) "SEALED FINAL" (FINAL collected right after DEV on the same pod; model freeze later on a Mac)

Read-only. Worktree `.worktrees/paper1-v4-run-limits`, branch `feature/paper1-v4-run-limits`, HEAD `14006f2`.
Paths are relative to `research/paper1-stochastic-service-queueing/`. No test, ruff or graphify command was run.
No prompt text and no FINAL row was read. Tags: [read] = verified by reading the cited lines; [inf] = inferred.

## Verdict

1. **The signed records are mostly compatible.** Most of them say "before FINAL is *opened*" (opened = read).
   Four places say "before FINAL is *run/collected*" or put the freeze on the pod; those need rewording.
2. **The code blocks (e) today.** In `FINAL` contract mode, the pod-side `freeze` and `collect` refuse to work
   without a verified 7B model-freeze bundle and a sealed 3B receipt. That is four gates in `src/paper1/`.
   Changing them is a Category B and guardrail 4 change, and it needs a new image.
3. **The analysis-side FINAL guard already has the shape (e) needs.** No code path opens `sealed-final/`
   without a verified frozen bundle. The measurement tools read only TRAIN and SELECTION.
4. **The current order A has a code cycle that (e) removes [inf].** The model freeze must contain the hashes
   of the FINAL schedules. Those schedules exist only in the FINAL scenario freeze, and that freeze needs the
   model freeze first.
5. **The 2026-10-13 runbook already describes (e).** It says FINAL can be collected in the same session once
   the collection contract is frozen, stored in `sealed-final/`, and opened only after the model freeze
   (`docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md:281-283`) [read]. It is an older, superseded design
   document, so it is precedent and not authority.

---

## 1. Signed rules and code paths that tie FINAL collection to the model freeze

Two kinds of freeze:

- **Scenario freeze (SF)**: `paper1ctl freeze`, on the pod. It fixes schedules, λ̂_cap, the deadline grid and
  the main manifest, and it comes before `collect`.
- **Model freeze (MF)**: on the analysis side. It is `freeze_models` + `write_frozen_model_bundle`, which write
  `manifest.json` and `freeze-receipt.json` (`analysis/main/service_model.py:3742`, `:3848`) [read].

### 1a. Records

| item | path:line | says | conflict | change |
|---|---|---|---|---|
| DR-1 common rules | `docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md:24`, `:184` | "FINAL is opened once" is kept unchanged | none if "opened" means read | Add one sentence: "opened" = first read of FINAL rows by any model analysis; collection is not opening [read] |
| DR-1 "held-out" | DR-1 `:47-48` | "FINAL runs never read before the freeze" | none | — [read] |
| DR-1 H1b | DR-1 `:81` | "The prediction is written into the freeze record before FINAL." | reword | → "…before FINAL is opened". Better: compute SCV₁ (TRAIN CL-MIX1 k = 1, seeds 11, 29) in the pre-FINAL gate and write it down before FINAL is collected, so the order stays the strictest possible [read] |
| DR-1 §4.2 | DR-1 `:132` | a failed H3 is never used to change a model "after FINAL" | none | — [read] |
| DR-2 Q2 | `docs/decisions/2026-11-14-paper1-dr2-model-set.md:47` | "FINAL runs only, opened once" | none | same clarification as DR-1 [read] |
| DR-2 R2.7 | DR-2 `:88-89` | capacity-consistency failure is "investigated before freeze" | none in wording; **risk** | Under (e), a failure found on the Mac comes after FINAL was collected on the same setup. Run R2.7 in the pre-FINAL gate (§3) [read]/[inf] |
| DR-2 R4.1 | DR-2 `:135-137` | M3 gets FINAL numbers only if WP5 reaches `FROZEN_WP5` | none (analysis-side) | — [read] |
| DR-2 R4.6 | DR-2 `:165-168` | "The 3B parameters are frozen before E5 FINAL-3B is **run**." | **reword** | → "…before E5 FINAL-3B is opened" [read] |
| DR-2 §9 | DR-2 `:247-249` | μ̂, G, … fixed in the "freeze record" | none | — [read] |
| DR-4 §5 top-ups | `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md:118-119`, `:124-130` | top-ups use new TRAIN/SELECTION seeds "only before the freeze, never FINAL"; capped at one seed per gate and cell | reword + **practical blocker** | "the freeze" is ambiguous; state that it means the MF. Under (e) the gates must be evaluated on DEV data before FINAL, in the same rental. Otherwise a top-up comes after FINAL on another host, which no rule covers (see §4) [read] |
| DR-4 §5 tail row | DR-4 `:128` | "otherwise declared before FINAL" | none | already declared in the sample-size draft §5 [read] |
| DR-4 R4.3 | DR-4 `:79-82` | reserve seeds "never added after FINAL numbers are seen" | none | 103, 107 are activated by the sample-size draft before FINAL (`2026-12-04-…-sample-size-draft.md:65`) [read] |
| DR-4 R4.9 | DR-4 `:160` | p99 at 0.92 may be INCONCLUSIVE, "declaring before FINAL" | none | done in draft §5 declaration 2 [read] |
| DR-4 R4.9b E6 | DR-4 `:167-169`, `:183` | predictions from "the frozen 7B models" | none (prediction side) | — [read] |
| DR-4 R4.11 | DR-4 `:202-203` | sample-size record signed after the pilot and before DEV | none | — [read] |
| DR-4 R4.12 | DR-4 `:205-213` | "Preferred: DEV, **freeze** and FINAL on one rented host without release"; a new host runs E0 + CAP-CAL and passes 5 % λ̂_cap before any FINAL run | **reword** | → "DEV and FINAL in one rental, without release; the MF follows off-pod". Rest unchanged (see §4) [read] |
| DR-4 §11 | DR-4 `:260` | "Split isolation; FINAL opened once; no FINAL top-up" | none | clarify "opened" [read] |
| DR-5 | `docs/decisions/2026-11-14-paper1-dr5-inference-and-verdicts.md:112-117` | d₀ = q₀.₉₀ of DEADLINE-CAL (ρ 0.40, seed 101) | none | DEADLINE-CAL stays in DEV `estimate` [read] |
| WP5 Q1-state contract | `docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md:13-14`, `:123` | frozen "before FINAL is opened"; G1–G7 pass → "open FINAL for the Q1-state pipeline" | none | — [read] |
| WP5 G5 = INCONCLUSIVE | WP5 `:126` | "One additional OPEN-DEV collection may be planned … FINAL is never used to resolve it." | **needs a rule** | Under (e) such a collection is after FINAL collection, on a new rental or host. FINAL stays unread, so there is no information leak. But the host/λ̂_cap rule for a post-FINAL DEV top-up is missing. Add a sentence [read]/[inf] |
| WP5 κ check | WP5 `:192-201` | computed after S0 freeze and CAP-CAL, before G5 | none | — [read] |
| Deadline-grid binding (O2) | `docs/decisions/2026-11-13-paper1-deadline-grid-binding-amendment.md:110-117` | the MF reads the DEV campaign's freeze; the FINAL check compares the frozen `deadline_grid_ms` with the FINAL campaign's grid, **at collect** | **needs code** | Move the O2 check from collect to the analysis-side FINAL gate (§1b, row C3) [read] |
| Headline display items | `docs/decisions/2026-11-13-paper1-headline-display-items.md:126-127`, `:213-214`, `:243-246` | primary deadline named "before FINAL"; deadlines equality shown "before FINAL is opened" | none | read as "opened" [read] |
| Measurement-origin / schedule guard | `docs/decisions/2026-11-16-paper1-v4-measurement-origin-and-schedule-guard.md:36`, `:46-47` | guards at SF and at collect, on schedules only | none | — [read] |
| DR-3 M7 | `docs/decisions/2026-11-14-paper1-dr3-workload-label-free-mix1.md:93` | EOS counting recorded in the freeze record | none | — [read] |
| Signature record | `docs/decisions/2026-11-14-paper1-v4-signature-record.md:18` | [DEV] values filled by the freeze records | none | — [read] |
| Order A (chat decision 2026-11-15) | `docs/plans/2026-11-15-paper1-v4-s6-contract-plan.md:223-227`; `docs/plans/2026-11-15-paper1-v4-s6-freeze-collect-reading.md:51-55` | DEV 7B → signed 7B MF → DEV 3B → 3B θ fit → signed 3B MF → one FINAL SF → E3, E6, E5. "Every freeze precedes every FINAL run." | **direct conflict** | Replace with the (e) order (§4). Keep "7B MF signed before any 3B fit" [read] |
| Code comment of the order | `src/paper1/nvidia_commands.py:5375-5377`, `:7047-7048` | "every calibration and both model freezes precede the one FINAL scenario freeze" | needs code | see §1b [read] |
| Sample-size draft (DRAFT, unsigned) | `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md:149-155`, `:187`, `:221` | freeze wait of about 91 h on the pod, options (a)–(d); R4.12 requalification between DEV and FINAL | **superseded by (e)** | (e) removes the pod-billed freeze wait, about 200 USD. Rewrite §6 and §7 (the caps table drops "freeze wait", and the balance check "before FINAL" moves to before DEV) [read] |
| Remediation acceptance (v2, historical) | `docs/decisions/2026-10-16-nvidia-remediation-acceptance.md:59`, `:142`, `:161-162` | G5 "PENDING_SEALED_FINAL_EMPIRICAL_EVALUATION"; post-O13 CPU MF → `evaluate_final_from_files` | none (consistent with (e)) | — [read] |
| Methodology revisions D9 | `docs/decisions/2026-11-01-paper1-methodology-revisions.md:33` | external3b DEVELOPMENT cells "before FINAL" | none | DEV-3B is still collected before FINAL [read] |
| Rental-1 branch records | `git show feature/paper1-pilot-rental1:…/docs/decisions/2026-11-25-paper1-v4-post-pilot-amendment-log.md` and `…-uniform-output-cap-amendment-draft.md:61`, `:69` | qualification size "for DEV and FINAL"; main freezes with a timing prior | none (these are about the SF) | — [read] |

### 1b. Code (`src/paper1/`, pod side)

| item | path:line | says / does | conflict | change |
|---|---|---|---|---|
| C1 FINAL SF needs the 7B MF | `src/paper1/nvidia_commands.py:6908-6931` (`prepare_candidate_main_manifest`) | for `contract_mode == "FINAL"`: `resolve_final_model_freeze_paths` + `verify_final_model_freeze_bundle`, receipt digest put into the main manifest | **blocks** | (e) needs a FINAL SF without an MF (for example a sealed mode that writes `model_freeze_receipt_sha256 = null`) [read] |
| C2 main manifest schema | `src/paper1/nvidia_evidence.py:2118-2131` (`build_main_manifest`), `:1854-1869` (`verify_manifest_integrity`) | FINAL manifest **requires** `model_freeze_receipt_sha256` and verified `model_freeze_evidence` | **blocks** | relax for sealed FINAL; the binding moves to analysis [read] |
| C3 collect: MF + O2 deadline check | `src/paper1/nvidia_commands.py:7441-7466` (`_run_collect_cmd`) | FINAL collect re-verifies the MF bundle and checks that frozen `deadlines_s` equal the FINAL SF `deadline_grids_ms` (main7b) "before any FINAL run is collected" | **blocks** | remove from collect and re-implement in the analysis FINAL gate: `open_final_gate` / `final_bundles` compares the MF deadlines with the FINAL SF grid [read] |
| C4 3B receipt sealed at the FINAL SF | `src/paper1/nvidia_commands.py:7035-7056` | v4 FINAL with E5: requires `model_freeze_receipt_path_external3b`, digest sealed in the manifest | **blocks** | drop it on the pod side; bind the 3B receipt on the analysis side before E5 rows are opened [read] |
| C5 E5 collect gate | `src/paper1/nvidia_commands.py:5633-5662` (`v4_e5_receipt_refusal`, called at `:7553`); `src/paper1/nvidia_contract.py:1360-1368` (`require_3b_freeze_receipt`) | E5 runs refused without the sealed 3B receipt | **blocks** | same as C4 [read] |
| C6 `require_final_executable` | `src/paper1/nvidia_contract.py:1327-1357`; called by `v4_final_config_refusal` `nvidia_commands.py:5620-5630`, `:7488` | FINAL only from a SIGNED sample-size config | none | keep [read] |
| C7 SF refused once FINAL artefacts exist | `src/paper1/nvidia_commands.py:5477-5492` (`v4_freeze_refusal`), `:7101` | "the scenario freeze precedes every FINAL run" | none | keep; this is the (e) invariant [read] |
| C8 FINAL SF = DEV calibration verbatim | `src/paper1/nvidia_commands.py:5523-5568`, `:5571-5617`, `:7024-7046` | the FINAL SF must equal the 7B DEV SF and the 3B DEV SF (λ̂_cap, deadline grid, d₀ labels) | none | DEV-3B SF must exist before the FINAL SF; it is an SF, not an MF [read] |
| C9 estimate refused in FINAL | `src/paper1/nvidia_commands.py:5422-5453` | FINAL uses the DEV calibration | none | — [read] |
| C10 `sealed-final/` write path | `src/paper1/nvidia_campaign.py:1174`, `:1285`, `:1984`; `src/paper1/nvidia_runtime.py:7986`; `src/paper1/nvidia_release.py:443` | FINAL runs are written to `sealed-final/`; the release excludes it | none | already in place [read] |
| C11 FULL_STUDY `nvidia-campaign-v4-main` | `src/paper1/nvidia_contract.py:471`, `:1077-1081`; `configs/nvidia-campaign-v4-main.toml:1-7` | FULL_STUDY runs DEV and FINAL stages in one campaign with no MF check (C1–C3 apply to `FINAL` only). E5 is always refused there (`nvidia_evidence.py:2208-2210`, external3b key "FINAL manifest only"). The C8 DEV-equality check is skipped. The header says "for accounting". | latent | Do **not** use it as a (e) shortcut: weaker guards and no E5 [read]/[inf] |
| C12 Tests pinned to today's order | `tests/test_nvidia_v4_execution_gates.py:57`, `:105`, `:135`; `tests/test_nvidia_v4_dev_7b_copy_check.py:115`, `:164`, `:170`; `tests/test_nvidia_remediation_audit.py:3951` (t11, "mandatory model_freeze_receipt_sha256 in FINAL manifest", about `:4229`) | encode C1–C5 | needs code | update under a Category B record (guardrail 6: do not just flip the expected values) [read] |
| C13 Image | memory: src FROZEN since T9 on image 2h; release from `nvidia_release.py` | C1–C5 are `src/paper1/` changes | **blocks without a new image** | a new image build + T9 cycle (billable/approval). It can ride the rebuild already needed for the SIGNED sample-size config (`docs/plans/2026-11-15-paper1-v4-release-pod-reading.md:72`, P7) [read]/[inf] |

### 1c. Cycle in today's order A [inf, high confidence; not run]

- `evaluate_final` refuses any FINAL run that is not in the frozen `queue_policy.final_schedule_sha256_by_run`
  (`analysis/main/evaluate.py:374-378`) [read].
- The adapter's `final_bundles._bind_gate` also requires the frozen map to equal this campaign's FINAL design
  hashes (`analysis/adapter/final_bundles.py:61-79`) [read].
- Those hashes come from the FINAL campaign's `qualification/scenario-freeze.json` offsets
  (`analysis/adapter/schedule.py:33-55`, `analysis/adapter/__main__.py:59-75`, `analysis/adapter/common.py:39-44`) [read].
- That file is written by `paper1ctl freeze`, which in FINAL mode needs the MF (C1).
- So under order A the MF needs the FINAL SF, and the FINAL SF needs the MF. No document resolves this (grep for
  "circular" found nothing relevant).
- Under (e) the cycle disappears: FINAL SF → collect FINAL → MF binds `final_schedule_sha256_by_run` from the
  FINAL SF (design data only, `analysis/adapter/schedule.py:1-6`).
- Recommended check: one test that runs the order A sequence end to end on a fixture.

## 2. Does analysis refuse FINAL rows without a frozen model manifest / receipt?

**Yes, in every path found** [read].

| guard | path:line | what it checks |
|---|---|---|
| `load_rows` split gate | `analysis/preregistered/campaign_rows.py:259-283` (gate at `:276-281`); `ALLOWED_SPLITS` `:42` | `splits` must be a subset of {TRAIN, SELECTION}, or `["FINAL"]` alone. FINAL needs a `FinalGate` holding the private `_GATE_TOKEN`; otherwise `ForbiddenSplitError`. Only FINAL reads `sealed-final/`. |
| `open_final_gate` | `campaign_rows.py:73-82` (`FinalGate` `:51-71`) | calls `load_frozen_model_bundle(manifest, receipt, expected_receipt_sha256=…)`: manifest/receipt integrity and the expected receipt digest. It carries the frozen `final_schedule_sha256_by_run`. It does **not** check (a) that the MF deadlines equal the FINAL SF grid (that is in collect, C3), (b) the 3B receipt for E5 rows, (c) any proof of time order. |
| adapter `final-bundles` | `analysis/adapter/final_bundles.py:81-95`, `:61-79`; `analysis/adapter/__main__.py:1-8` | the gate schedule hashes must equal the FINAL design hashes **before** `load_rows(…FINAL…)`; deadlines from the SF via `frozen_deadlines_s` (`analysis/adapter/common.py:47-54`) |
| `evaluate_final_from_files` | `analysis/main/evaluate.py:3838-3850` | `load_frozen_model_bundle` before any FINAL bundle path is opened |
| `require_split` | `analysis/main/length_model.py:23-37` | any FINAL row raises `FinalSplitLeakageError`; used by `fit_length` `:215`, `:507`, `score_hazard_on_selection` `:599`, `fit_service` `service_model.py:813`, family selection `:1947-1948`, `:2056-2057`, `estimate_mu` `service_rate.py:282`, `coverage_report` `coverage_gates_v4.py:102`, `length_checks.py:69`, `:175` |
| pod verifier (today) | `src/paper1/nvidia_evidence.py:1407-1580` (deadlines `:1367-1405`) | full MF bundle verification incl. O2; used at SF and collect (C1, C3); move or reuse on the analysis side |
| tests | `tests/analysis/test_campaign_rows.py:42`, `:48`; `tests/analysis/adapter/test_adapter.py:165`, `:293`; `tests/analysis/test_evaluation.py:605`, `:615`, `:644` | FINAL cannot be requested; `sealed-final/` is never opened; a bad receipt refuses |

**Measurement-side tools read TRAIN and SELECTION only. Verified:**

- `measurement_report_v4.py`: `SPLITS = ("TRAIN","SELECTION")` `:50`; `load_rows(..., splits=SPLITS)` `:481`.
  FINAL runs are listed as `NOT_COMPUTED` ("FINAL run, not opened") `:26-28`. The warm-up reader reads
  `raw/` only `:396-405` [read].
- `diagnostics_v4.py`: `load_rows(..., splits=report_mod.SPLITS)` `:250`; docstring `:15-17` [read].
- `coverage_gates_v4.py`: `require_split(train,"TRAIN")` `:102` [read].
- `raw_bundle_fields_v4.py:24`: never opens `sealed-final/` [read].
- **Gap:** today no tool computes M1–M9 or any sealed-data QC on FINAL runs. "M8 across loads on FINAL needs a
  post-FINAL N-only report, which does not exist" (`2026-12-04-…-sample-size-draft.md:202`) [read].
- So under (e) the "allowed operations on sealed data" are, today: the collect-time ledger/run status and raw
  evidence capture on the pod, and the COPY_VERIFIED copy check (`nvidia_raw_evidence.py:938`). Nothing else.
- A blind FINAL QC (schema, count, status, drain, W + S = T as PASS/FAIL only) would be new code and a new rule.

## 3. DEV checks that exist as code (candidates for a fast pre-FINAL gate)

| check | entry point | inputs | notes |
|---|---|---|---|
| M1–M5, M7–M9 + KV-sampler pair, per run | `python -m analysis.preregistered.measurement_report_v4 --campaign-dir D --asset-root A --out F [--rehearsal]` → `build_report` `measurement_report_v4.py:478`, `main` `:557-592`; check functions `measurement_checks_v4.py:58` (M1), `:89` (M2), `:105` (M3), `:145-155` (M4), `:172` (M5), `:194` (M7), `:207` (M8), `:247` (M9), `:264` (sampler pair) | campaign tree (ledger, `raw/` bundles, sidecars), asset root (`check_asset_root`) | exit 1 on blocking failures; already used mid-rental on the Mac against an export (`docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/p2-mac.sh:255-261`, `:358-360`) [read] |
| μ̂(c) precision R2.6, capacity consistency R2.7, trajectory gate R2.2 (M6), G, τ̂ | `python -m analysis.preregistered.diagnostics_v4 --campaign-dir D --asset-root A --out F` → `build_diagnostics` `diagnostics_v4.py:247`; `mu_hat_section` `:94` (calls `estimate_mu(counted, k, lambda_cap_rps=capacity)`); `batching_gain_section` `:138`; `tau_hat_section` `:201` | trace sidecars, `qualification/capacity-<model>.json`, request rows | `estimate_mu` `analysis/main/service_rate.py:267`: per c `passes_precision`; R2.7 `gap`/`consistent` with tolerance 0.10 (`:29`, `:343-349`); D_c ≥ 1 600 at CL levels (`:27`) [read] |
| C_adm coverage (≥ 100/level, contiguous), R3.12 distinct prompts (≥ 200/mark), R3.8 hazard support (≥ 50 cap hits and ≥ 50 natural stops/mark), R2.6 gate, slice-cell gate | `analysis/preregistered/coverage_gates_v4.py:96` `coverage_report(train, mu_estimate=…, prompts_by_cell=…)`; gates `:34`, `:46`, `:60`, `:69`, `:87` | TRAIN row dicts with keys `split, mark, prompt_id, c_adm, generation_mode, output_tokens, output_max_tokens` (`:5-6`) | **No CLI and no adapter from campaign rows to these keys.** Only tests call it (`tests/analysis/test_v4_sample_size_and_gates.py`, `tests/test_uniform_output_cap.py`) [read]/[inf from grep] → needs a small wrapper |
| cap invariance, C_adm TOST | `analysis/preregistered/length_checks.py:57`, `:154` | TRAIN rows | library only [read] |
| WP5 G1–G7 | only `analysis/preregistered/wp5_contract.py:49` (`validate_frozen_wp5_contract`, contract schema) and `analysis/main/evaluate.py:4283` (`evaluate_selection_adequacy`, needs a frozen manifest) | — | no gate-evaluation entry point for G1–G4 and G6–G7 found [inf from grep]; G3/G5 need a fitted kernel, so they are MF-side, not a fast pre-FINAL gate |
| H1b SCV₁ | none | CL-MIX1 k = 1 TRAIN S rows | not implemented; a few lines on `load_rows(["TRAIN"])` [inf] |

**Pod availability:**
- `analysis/preregistered/*` and `analysis/main/service_rate.py` are not in the release sources
  (`src/paper1/nvidia_release.py:323-330` lists only `analysis/main/{evaluate,length_model,probability_scores,queue_models,service_model,uncertainty}.py`) [read].
- So the gate runs either on the Mac on a mid-rental DEV export, with the pod idle meanwhile (pilot-2 pattern),
  or after they are added to the image.

## 4. What happens under (e)

- **R4.12 host identity.** DEV and FINAL run in one rental with no release, so `|λ̂_cap(new) − λ̂_cap(DEV)| ≤ 5 %`
  applies only if the pod is lost between DEV and FINAL. Code is unchanged (C8; `host_identity_evidence` is
  separate evidence, `nvidia_commands.py:5533-5536`). The "freeze on one host" wording is dropped (DR-4 `:207-208`).
  The sample-size draft option (b) (stop the pod during the freeze, R4.12 requalification) becomes moot
  (`…sample-size-draft.md:154`, `:221`) [read].
- **DEV-3B and E5 order.** New pod order:
  1. qualify, estimate (CAP-CAL + DEADLINE-CAL, 7B)
  2. SF dev → collect DEV-7B
  3. estimate 3B → SF dev-3b → collect DEV-3B
  4. pre-FINAL gate
  5. FINAL SF (needs both DEV SFs, C8)
  6. collect E3, E6, E5
  7. S6 closing check
  8. export, COPY_VERIFIED, release

  Then on the Mac: 7B MF (signed) → 3B θ fit on the frozen 7B structure → 3B MF (signed) → open FINAL.
  - E5 is collected before the 3B MF, so the 3B receipt binding moves to analysis (C4, C5).
  - DR-2 R4.6 must be reworded.
  - "7B MF signed before any 3B fit" (order A) is kept.
  - E6 and E5 run after E3 inside one collect, as today (macroblock order) [read]/[inf].
- **Top-ups (DR-4 §5).** A top-up after release means a new host, after FINAL collection.
  - FINAL is unread, so there is no information leak.
  - But TRAIN would mix hosts, and no rule covers that (R4.12 compares FINAL with DEV only).
  - Hence the coverage gates (C_adm, R2.6, R3.8, R3.12) must run in the pre-FINAL gate.
  - Independently of (e), no campaign id accepts extra seeds: v4-dev seeds are fixed to (11, 29, 47, 61, 79)
    and `_validate_campaign` enforces that (`nvidia_contract.py:1072-1074`, `:1381-1386`). So any top-up needs a
    new campaign id and config, and code [read].
  - WP5 G5 INCONCLUSIVE → "one additional OPEN-DEV collection" (WP5 `:126`) is necessarily post-FINAL under (e)
    and needs a host rule [read]/[inf].
- **d₀ / DEADLINE-CAL.** Unchanged. DEADLINE-CAL runs in DEV `estimate`. The FINAL SF carries the DEV grid
  verbatim (C8). The only change is that the O2 equality check moves from collect to the analysis gate (C3).
  The MF should take `deadlines_s` from the SF grid (`analysis/adapter/common.py:47-54`) [read].
- **S6 closing check (draft §5).** "After the model's last FINAL run, in the same rental, before pod release …
  same seeds 1101, 1102 … paired difference" (`…sample-size-draft.md:93-103`).
  - Unchanged and simpler: it is still in the same rental.
  - The opening-to-closing span is now DEV + FINAL with no idle freeze wait.
  - The (i)/(ii) implementation choice is still open [read].
- **Money.** (e) removes the pod-billed freeze wait: about 91 h and 200 USD
  (`…sample-size-draft.md:149`, `:187-190`). Total is about 120 h, 263 USD.
  - The balance check "before FINAL" (`:192`) collapses into one check before DEV, covering DEV + FINAL caps.
  - It needs the pre-FINAL gate time and a mid-rental export added [read]/[inf].

## Blocking items

1. **C1–C5 (`src/paper1/`).** The FINAL SF and FINAL collect require the 7B MF bundle and the sealed 3B receipt.
   Under guardrail 4 and Category B, they need a decision record, then code and test changes (C12), then a new
   image (C13).
2. **Order A is a signed chat decision** (`s6-contract-plan.md:223-227`). It must be replaced by a signed (e)
   record, and the DR-2 R4.6, DR-1 H1b and DR-4 R4.12 wording must change with it.
3. **No pre-FINAL coverage-gate tool.** `coverage_report` has no CLI and no row adapter. Without it, DR-4 §5
   top-ups cannot be decided before FINAL.
4. **Analysis-side FINAL gate is missing two checks.** It must gain the O2 deadline check and the 3B-receipt
   binding for E5 before collect stops doing them. Otherwise those bindings are lost.

## Open questions

1. Is a "blind" QC of FINAL runs allowed on the pod, and which outputs may it show? For example schema, counts,
   status and drain, plus M1 as PASS/FAIL only, with no S/W/T statistics. The 2026-10-13 runbook allowed only
   schema/IDs/count/timestamps/errors (`:281`).
2. Should the MF receipt commit to the `sealed-final/` inventory digest (COPY_VERIFIED)? That would bind the FINAL
   data to the model it was opened against. A record of when FINAL was first opened would also help.
3. What is the host rule for a post-FINAL TRAIN or SELECTION top-up (DR-4 §5, WP5 G5 INCONCLUSIVE): requalify
   with 5 % λ̂_cap against DEV, or forbid it?
4. How long may the pod wait for the pre-FINAL gate? It needs a mid-rental DEV export to the Mac (both
   `measurement_report_v4` and `diagnostics_v4` run there today), or the tools added to the image.
5. Is the order A cycle (§1c) real? Confirm with one fixture test before designing the replacement.
6. Does `paper1ctl collect` or `status` print any FINAL outcome statistic to stdout or logs? Not verified. The
   runbook requires that no FINAL outcome distribution is shown (`docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md:300`).
