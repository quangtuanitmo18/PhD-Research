# Paper 1 — spec v4 item S6: contract schema 1.3.0 and campaign v4 configs (implementation plan)

- **Date:** 2026-11-15
- **Status:** PLAN for review. No code of S6 is written. Branch `feature/paper1-v4-model-layer`,
  head `003620d`.
- **Scope source:** `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md` §3 S6; signed
  `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` §1–§2, R4.9b, R4.12;
  `docs/decisions/2026-11-14-paper1-v4-signature-record.md` §4 (S6 may change `src/paper1/`).
- **Method:** the current contract, workload builder, calibration and runner were mapped by
  reading on `003620d`. The map was produced by a delegated read-only pass; the author of this
  plan re-read these references himself: `cli.py:103-106`, `nvidia_qualification.py:95-102` and
  `:2097-2104`, `nvidia_workload.py:54`, `:1299-1326`, `nvidia_campaign.py:262-271`,
  `nvidia_commands.py:4840-4843`, `tests/test_nvidia_contract_v3.py:27-31`, and
  `nvidia_contract.py:184-483`. The other references come from the delegated pass and are
  re-read in the step that touches them. Items marked [X] were checked there by an in-memory
  call (no file written). No test was run for this plan; nothing here is a test result.

## 1. What the map shows (facts that shape the plan)

1. **Schema dispatch is `== "1.2.0"` almost everywhere.** A 1.3.0 config would silently take
   the v1/v2 path in `CampaignConfig.to_json_bytes` (`src/paper1/nvidia_contract.py:216-231`),
   `_canonical_cells_bytes` (`:789-803`), `_parse_cell` (`:499-502`, `:558`), `_parse_config`
   (`:588-596`), `_validate_typed_immutable_config` (`:700-741`), the open-loop rule
   (`:876-885`), `build_assets` (`src/paper1/nvidia_workload.py:910-915`) and
   `_load_campaign_v2` (`:1667-1671`). A "1.2.0 or later" predicate is needed.
2. **Serialisation uses `asdict`.** Any new `CellConfig` / `RunPlan` field changes the bytes of
   every schema unless it is dropped for schemas below 1.3.0. The digests of the v1 and v2
   configs are pinned (`tests/test_nvidia_contract_v3.py:27-48`); **the v3 config digests are
   not pinned anywhere.**
3. **What rejects v4 today is the mode-level rules, not the cell shape.** CLOSED_LOOP or
   SEQUENTIAL with `workload_id = "MIX1"`, NATURAL_EOS and no marks already passes the per-cell
   rules and the v3 prompt selector [X]. Rejections: the `(schema, campaign_id)` table
   (`:366-376`), seed tuples (`:815-822`), "≥ 2 TRAIN and ≥ 3 SELECTION" (`:969-974`), the
   dev-tail rule (`:762-769`, `:975-981`), "exactly 3 FINAL seeds" (`:990-995`), fixed run and
   completion totals (`:982-1011`, `:1034-1038`), two sampling classes only (`:1058-1064`),
   unknown fields and enum values (`:505`, `:552`).
4. **Arrival randomness is drawn once, at asset-build time,** as unit-rate exponential
   increments keyed by `(run_id, phase, "unit-exponential")`
   (`src/paper1/nvidia_workload.py:1301`, `:1323-1326`); offsets are `integrated / (ρ·λ̂_cap)`
   (`:3040-3045`; `src/paper1/nvidia_calibration.py:452-455`). `run_id` contains the campaign id,
   stage, cell id and seed, so E6 and E3 streams differ by construction.
5. **The run path does not depend on the inter-arrival law** once the frozen schedule exists
   (`src/paper1/nvidia_runtime.py:7118-7140`), but about ten places test membership in
   `{POISSON_RHO, PERIODIC_POISSON}` (list in §3, step 3).
6. **`cli.py:106`, `:115` are not the campaign CLI.** They are the Mac pilot commands
   (`pilot-inventory`, `pilot-smoke`, `pilot-run`); the NVIDIA commands have no `--seed`
   choices. The spec's "CLI seed choices follow the config" has no target.
7. **`prefix_cache = true` is already refused** for every schema (`:825-830` [X]) and the launch
   command hard-codes `--no-enable-prefix-caching` (`src/paper1/nvidia_runtime.py:2543-2574`,
   `:3398-3400`). Only a test is missing.
8. **The run-time GPU gate is the substring `"A100"`** plus memory ≥ 81 920 MiB
   (`src/paper1/nvidia_qualification.py:95-102`, `:2097-2119`). It does not tell SXM from PCIe.
9. **Every edit of a tracked source changes the release pin** (`environment/nvidia/release.json`,
   87 files) and needs `scripts/sync_release_hashes.py`. Several contract test files are
   digest-pinned (`tests/test_nvidia_contract.py`, `test_nvidia_campaign.py`,
   `test_nvidia_runtime.py`, `test_nvidia_workload.py`, `test_cli.py`, `test_nvidia_calibration.py`,
   `test_nvidia_qualification.py`); new tests go into new files.

## 2. Decisions needed from the researcher before coding

| # | Question | Proposal | Why |
|---|---|---|---|
| Q1 | The spec asks to change the seed choices in `cli.py`. | Do not touch `cli.py`. | Finding 6: those are Mac pilot commands; the change would do nothing for v4 and edits a pinned test file. |
| Q2 | E3 per-run targets are fixed only after the pilot (R4.8, R4.11), but the FINAL config is validated by exact totals today. | For 1.3.0 the contract checks per-cell targets against **bounds** (E3: floor ≤ n ≤ 20 000, total E3 ≤ 220 000; every other stage: the exact DR-4 §1 value). `configs/nvidia-campaign-v4-final.toml` is written now with the pre-§6 values (E3 168 000) and rewritten once from the signed sample-size record; its digest is pinned at that point. | Otherwise the contract must be edited again after the pilot. |
| Q3 | Reserve seeds 103, 107 (R4.3, R4.8b) cannot be expressed: a seed must be in `config.seeds`. | Root key `reserve_seeds = [103, 107]` in the 1.3.0 FINAL config; they produce no runs. A cell may list a reserve seed only in the rewrite of Q2, only for E3 at 0.85 and 0.92, and only as FINAL. | Fixes the reserve seeds now without creating runs. |
| Q4 | GAMMA_RENEWAL stream: the spec says "keyed by the cell id". | Key `(run_id, phase, "unit-gamma")`; the Poisson label `"unit-exponential"` is untouched. | `run_id` already contains the cell id; a new label keeps every Poisson draw byte-identical. |
| Q5 | GPU name gate (review reminder: name must contain "A100-SXM4-80GB"). | Tighten the default allowed substring from `"A100"` to `"A100-SXM4-80GB"` in `nvidia_qualification.py`, for every campaign. The `H100` override path stays as it is. | R4.12 locks the hardware class; today a PCIe A100 passes. It also tightens v2/v3 runs, which do not exist yet on rented hardware. Alternative: v4-only expectation carried in the release descriptor — more code on the gate. |
| Q6 | Should the four v4 configs enter `environment/nvidia/release.json` (87 → 91 files, new `phase_campaigns_v4` block)? | No, not in S6. | Spec §6: release v14 is out of scope. Consequence: the release tooling will not ship v4 configs until that release item exists. |
| Q7 | The DEV phase of v4 contains 3B stages; `nvidia_commands.py:4842` assumes PILOT and DEVELOPMENT are single-model phases. | Read that path first (step 5); if it blocks, put CL-MIX1-3B and OPEN-DEV-3B in the `main` (FULL_STUDY) config only and keep `dev` for 7B. | Not yet read beyond that line. |
| Q8 | Pilot v4 config and its contract rules. | Deferred to S8, as the spec does; S6 adds only the `("1.3.0", "nvidia-campaign-v4-pilot")` table entry when S8 lands. | The pilot shape (≈ 39 runs) is defined in S8. |

Not a question, stated for the record: the asset builder for 1.3.0 (label-free slice and
selector) is S7. After S6 a v4 config loads, validates and expands into runs; assets for it
cannot be built until S7.

### 2.1 Decisions (researcher, chat, 2026-11-15)

First answer: "Duyệt cả tám". Then, in a second message (text prepared in the review session),
the conditions below; they prevail where they differ from the proposals in the table.

- **Q1** agreed: `cli.py` is not touched.
- **Q2** agreed with conditions: the FINAL config written now carries status `PROVISIONAL` and
  the contract refuses to execute FINAL from a `PROVISIONAL` config; the rewrite binds the
  SHA-256 of the signed sample-size record and the contract checks that n per load equals that
  record exactly. Bounds are used only for the provisional file.
- **Q3** agreed: reserve seeds may generate runs only at 0.85 and 0.92 and only when the signed
  sample-size record activates R4.8b.
- **Q4** agreed: arrival stream keyed `(run_id, phase, "unit-gamma")`; Poisson schedules stay
  byte-identical.
- **Q5** agreed for all campaigns: the `nvidia-smi` name must contain `A100-SXM4-80GB`.
- **Q6** agreed for now; the four v4 configs must be in `release.json` before the image build
  (P4, gate G2).
- **Q7** read first. Invariant whatever the layout: 3B calibration runs use TRAIN prompts only,
  and the contract requires the 3B freeze record before any E5 run. If DEV is single-model,
  a separate `dev-3b` config is preferred over putting 3B calibration into `main`.
- **Q8** agreed (S8).
- Step 0 (pin the v3 digests first) agreed.
- Added by a signed note, `docs/decisions/2026-11-15-paper1-dr4-e6-request-reuse-note.md`: an E6
  run reuses the request sequence of the E3 run at 0.75 with the same seed; only the
  inter-arrival times differ.

Consequences for the steps below:

- Step 1 adds a root table for the E3 sample sizes: `status = "PROVISIONAL"`, or
  `status = "SIGNED"` with the path and SHA-256 of the machine-readable sample-size record (the
  JSON body of `analysis/preregistered/sample_size_open_loop.py`, signed after the pilot).
- Step 2 adds two execution gates, separate from validation (a provisional config must still
  load so that DEV planning can read it): `require_final_executable(config)` refuses
  `PROVISIONAL` and, for `SIGNED`, re-hashes the record and compares every E3 target with it;
  `require_3b_freeze(...)` refuses an E5 run without the 3B freeze receipt. Where the runner
  calls them is fixed in step 5 after the run entry points are read; until then the gates exist
  and are tested but are not yet wired, and the step report says so.
- Step 3 covers only the arrival process of E6. The reuse of E3 request rows is implemented in
  the v4 asset builder (S7); step 2 records the link in the cell table
  (`request_sequence_from = "E3/RHO075"`).

## 3. Steps (one commit each; tests in new files)

**Step 0 — pin what must not change.** New `tests/test_nvidia_contract_v4.py`: SHA-256 of
`to_json_bytes()` and of `_canonical_cells_bytes()` for the four v3 configs, captured on
`003620d` before any contract edit, plus run counts 145 / 57 / 202. Passes before and after
every later step.

**Step 1 — schema 1.3.0: parse and serialise.**
- `V4_SCHEMA_VERSION = "1.3.0"`; helper `_at_least_v3(schema)`; replace the `== V3` dispatch at
  the places listed in §1.1 (contract only in this step).
- New fields: `CellConfig.completion_target`, `CellConfig.attempt_budget`,
  `CellConfig.interarrival_shape` (all `None` by default); `RunPlan.interarrival_shape`;
  `CampaignConfig.reserve_seeds` (Q3). Allowed in `_parse_cell` / `_parse_config` only for
  1.3.0; dropped in `to_json_bytes` and `_canonical_cells_bytes` for every older schema;
  `_validate_typed_immutable_config` requires them unset for older schemas;
  `_campaign_from_json` (`nvidia_workload.py:3147-3169`) round-trips them.
- `seed_splits` subset rule (`:558`) extended to 1.3.0.
- Tests: v1/v2 digests (existing test) and v3 digests (step 0) unchanged; a 1.2.0 config with a
  v4 field is refused; round trip.

**Step 2 — v4 validation rules.**
- Mode table: `("1.3.0", "nvidia-campaign-v4-{dev,final,main}")`.
- Seeds: DEVELOPMENT `(11, 29, 47, 61, 79)`; FINAL `(11, 29, 47, 83, 89, 97)`; FULL_STUDY the
  union in that order. Any other tuple refused. `reserve_seeds` must equal `(103, 107)` when
  present and is allowed only in FINAL and FULL_STUDY.
- A v4 cell table in code (stage, cell id, model, arrival mode, generation mode, workload or
  mark, seed → split, completion target): E1-min (4 cells), CL-MIX1 (k = 1 as SEQUENTIAL + MIX1,
  R4.2; k ∈ {2, 4, 8, 12, 16} CLOSED_LOOP), OPEN-DEV (3), E3 (6), CL-MIX1-3B (5), OPEN-DEV-3B (1),
  E5 (2), E6 (1). The validator compares the config with the table (exact, except E3 targets
  under Q2). Stages E2, E4, MIX2 cells and E5 S01–S04 are refused by absence from the table.
- `_requires_dev_tail` returns `False` for 1.3.0; all v4 cells are ORDINARY; `completion_target`
  is required per cell and `attempt_budget = ⌈1.1 · target⌉` exactly (the v2/v3 ratio:
  2 200 / 2 000, 11 000 / 10 000).
- FINAL-stage set at `:896` gains `E6`.
- Totals asserted from the table: dev 4 + 24 + 15 (+ 10 + 2, see Q7) runs; final 36 + 12 + 6;
  main 109 runs and 278 000 completions before §6.
- `_expand_runs_unchecked` (`:1058-1064`): per-cell target and budget when the schema is 1.3.0.
- Tests: counts; each refusal (seed outside the record, wrong target, extra stage, TAIL class,
  `prefix_cache = true`, reserve seed misuse); v3 regression.

**Step 3 — GAMMA_RENEWAL.**
- `ArrivalMode.GAMMA_RENEWAL`; `interarrival_shape` required (> 0) for it and refused for every
  other mode; E6 must have 0.5.
- Generator (`nvidia_workload.py:1301-1334`): for a gamma run,
  `increment = rng.gammavariate(alpha, 1 / alpha)` with the stream of Q4; row field
  `unit_rate_gamma_increment`, `schedule_mapping = "RHO_LAMBDA_CAP_GAMMA_RENEWAL"`. The
  integrated draw and the mapping `offset = integrated / (ρ·λ̂_cap)` are unchanged, so the mean
  inter-arrival time is 1/λ and its SCV is 1/α.
- Membership tests to extend to the new mode: `nvidia_workload.py:54` (`_OPEN_MODES`);
  `nvidia_campaign.py:262-271` (adapter kind), `:298-327` (warm-up plan);
  `nvidia_commands.py:3608`, `:4144-4147`, `:5453-5460`; `nvidia_release.py:4094-4097`;
  `nvidia_runtime.py:7101-7117` (regime label), `:5733`; the skeleton loader fallback that
  guesses stage and ρ from the run-id string (`nvidia_commands.py:3211-3238`) is made to refuse
  a 1.3.0 run it cannot resolve from `campaign.json`.
- **Warm-up of an E6 run:** Poisson at ρ·λ̂_cap, as for POISSON_RHO cells (DR-4 R4.9b: "the same
  warm-up exclusion as E6" for the E3 contrast). Stated here because the record does not spell
  it out.
- Tests (spec S6): 10⁵ draws, mean within 1 % of 1/λ and SCV within 3 % of 1/α; α = 1 passes a
  Kolmogorov–Smirnov test against the exponential law; Poisson cells keep their rows (digest of
  a small v3 fixture build before and after); determinism by seed; E6 and E3 at 0.75 do not
  share increments.

**Step 4 — configs.** `configs/nvidia-campaign-v4-{dev,final,main}.toml` written from the v3
files (v1–v3 untouched), `prefix_cache = false`, `[workload]` pointing at the v4 slice
directory that S7 defines (placeholder name fixed here, used by S7). Tests: each loads and
validates; counts equal DR-4 §1.

**Step 5 — scenario freeze labels and phase assumption.**
- `ScenarioFreeze.deadline_quantiles_ms` written by `freeze_rates_and_deadlines`
  (`nvidia_calibration.py:333`, `:478-500`) and by `scenario_freeze_payload`
  (`nvidia_evidence.py:703`) only when the campaign schema is 1.3.0, so v3 freeze digests do not
  change; loader at `nvidia_calibration.py:650`. Removes the strict xfail added in `fe1e12e`.
- Read `nvidia_commands.py:4842` and its consumers (Q7); change or restructure as decided.

**Step 6 — GPU name gate** (only if Q5 is approved), with a test: "NVIDIA A100-SXM4-80GB"
passes, "NVIDIA A100 80GB PCIe" is refused.

After each step: the step's tests, `tests/test_nvidia_contract*.py`,
`tests/test_nvidia_workload*.py`, `tests/test_nvidia_campaign.py`,
`tests/test_nvidia_remediation_audit.py`, `tests/test_m4_2_adversarial_challenger.py`; `ruff`;
`git diff --check`; `scripts/sync_release_hashes.py` when a tracked file changed. After step 6:
the full suite, with `PYTHONPATH=src` and the import paths printed.

## 4. Risks

- **Byte identity of v1–v3.** One missed `asdict` field changes old digests. Guard: step 0 and
  the existing v1/v2 digest test run after every step.
- **Runner switches.** A missed membership test would treat a gamma run as closed loop. Guard:
  a test that expands the E6 run and walks adapter kind, warm-up plan, budget estimate and
  regime label.
- **The table in step 2 duplicates the configs.** That is intended (the config cannot drift from
  the signed record), but the E3 targets must stay open until the sample-size record (Q2).
- **Size.** Steps 1–3 touch seven tracked sources; each step moves the release pin. Expect one
  hash-sync per step.

## 5. Not in this plan

S7 (label-free slice and selector, v4 asset build), S8 (pilot v4 config, per-run checks,
out-of-band KV sampling: separate process, at most 1 Hz, never on the request path), S11,
release v14, any GPU action.

## 6. Status and decisions after the plan (2026-11-15)

Decisions taken in chat after the reading report
`docs/plans/2026-11-15-paper1-v4-s6-freeze-collect-reading.md`:

- **Order A.** DEV 7B (TRAIN + SELECTION) → signed 7B analysis freeze (structure and parameters
  selected on 7B SELECTION) → DEV 3B → 3B re-estimation of θ on the frozen 7B structure → signed
  3B freeze → one FINAL scenario freeze → E3, E6, E5. Every freeze precedes every FINAL run. The
  7B analysis freeze is signed before any 3B fit.
- Gates wired as proposed (gate (i) after the config is resolved; gate (ii) as a pre-scan that
  refuses the whole collect; both print `collect refused: <reason>`); the sample-size record is
  resolved relative to the campaign directory; no fallback to a sibling
  `nvidia-campaign-v2-dev` bundle for v4; freeze refuses once a FINAL run artifact exists;
  estimate refuses once `scenario-freeze.json` exists. The digest of the 3B model-freeze receipt
  is sealed in the main manifest at the FINAL freeze.

| Step | Commit | State |
|---|---|---|
| 0 pin v3 digests | `bb1a69a` | done |
| 1, 2, 4 schema, rules, configs, gates defined | `cf9da07` | done |
| 3 GAMMA_RENEWAL | `1855fdc` | done |
| 5a freeze labels | `e53cd38` | done |
| 6 GPU name gate | `f509363` | done |
| 5b gates wired into estimate / freeze / collect | this commit | done |

Added after the review of step 5b (chat, 2026-11-15):

- The default 7B bundle location `manifest/frozen-models-main7b/` inside the campaign is
  accepted; only the cross-campaign fallback had to go.
- **7B copy check.** The scenario freeze of `nvidia-campaign-v4-dev-3b` carries a copy of the 7B
  calibration (the freeze command has no 3B-only mode). The FINAL freeze of a v4 campaign with
  E5 cells now requires the two DEV scenario freezes, copied into the FINAL campaign directory
  and named by `dev_scenario_freeze_path` and `dev3b_scenario_freeze_path`; each is verified
  against its own digest and their 7B parts (capacity, capacity evidence digest, deadline grid,
  deadline source digest, quantile labels) must be identical. The check holds only if the 3B
  calibration campaign reuses the 7B calibration files unchanged, which is the intent.
- **Correction (researcher, later the same day).** An earlier version of this paragraph said
  that the 7B values of the FINAL freeze come from the FINAL directory's own calibration files
  "because DR-4 R4.12 allows a re-calibration on a new host". That reading of R4.12 was the
  implementer's and is withdrawn: λ̂_cap (which defines ρ_nom and the schedules) and the
  deadline grid with d₀ are DEV quantities frozen with the models. The 7B and 3B entries of the
  FINAL scenario freeze must be byte-identical to the two DEV freezes
  (`v4_final_freeze_equals_dev_refusal`); calibration files in the FINAL directory may only be
  verbatim copies of the DEV ones. A CAP-CAL on a new host under R4.12 is separate evidence
  (`host_identity_evidence`: |Δλ̂_cap| / λ̂_cap ≤ 5 %) and never enters a freeze.
- **Not done:** no command yet runs that CAP-CAL into its own file; today `estimate` writes
  `capacity-<model>.json`, which is exactly what must not be fed to the FINAL freeze. To be
  designed with the pilot runbook (S8).
- **G-code criterion** restated by the researcher: no new failures relative to the baseline in
  the same environment. The 15 Mac/MLX test files, run in the worktree with copy-on-write
  copies of `.venv-mlx` and `data/interim/`: 706 passed, 15 failed at `d8064c5` and at the v14
  baseline `719f723`, with identical failure sets (13 `directory is absent or is a symlink`,
  1 `runtime_version_attestation_failed`, 1 `AssertionError`).

- **Full suite at `59d843b`** (worktree with the Mac/MLX environment copied in, Python 3.12.14,
  `PYTHONPATH=src`, nothing else running): 3 468 passed, 15 failed, 0 errors in 48 min 57 s.
  The 15 failures are exactly the 15 of the v14 baseline `719f723` in the same environment.
  One run earlier, at `fca89b1`, had a sixteenth failure,
  `tests/test_nvidia_raw_evidence.py::test_late_trace_append_does_not_change_captured_bytes`
  (`dry-run estimate rc=2`); it passed in the two full runs before, three times alone, and in
  this run. Other pytest sessions were running on the machine during the `fca89b1` run; the
  cause was not established beyond that.

### Pending before G-code (not done; they need the v4 asset builder of S7)

1. `collect` end to end with a real v4 FINAL config and built v4 assets, without the test hook
   `runs`: gate (i) refuses a `PROVISIONAL` config and accepts a `SIGNED` one whose record is in
   the campaign `manifest/`.
2. The same path with E5 runs: gate (ii) refuses without the sealed 3B receipt and accepts with
   it; the FINAL freeze refuses without `model_freeze_receipt_path_external3b` and seals the
   digest in the main manifest (`build_main_manifest` with the new key is not exercised by any
   test yet).
3. `collect` with an E6 run: the run is in the open-loop list, its schedule is verified against
   the frozen schedule, its warm-up is `FROZEN_WARMUP_SCHEDULE`, and it reaches
   `backend.execute_run` with adapter `open_loop_precomputed`.
4. The skeleton loader on a built v4 asset directory resolves every v4 run from `campaign.json`
   (today only the refusal of the name-based guess is tested).
5. Full suite and `graphify update .`.

Also open, not part of S6: the sample-size tool does not emit the `p1-e3-final-sizes-v1` record
that gate (i) reads, and R4.8b (eight seeds) is not counted in the total under the cap
(`analysis/preregistered/sample_size_open_loop.py`).
