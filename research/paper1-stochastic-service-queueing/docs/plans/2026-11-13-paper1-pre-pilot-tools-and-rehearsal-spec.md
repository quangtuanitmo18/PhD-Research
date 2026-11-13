# Paper 1: pre-pilot analysis tools and end-to-end rehearsal — implementation spec (2026-11-13)

**Status: SPEC FOR REVIEW. No code written.** Branch `feature/paper1-pre-pilot-tools`, cut from
`main` 0a9d954. Stop point: researcher review of this spec, and signature of the open decisions
in §5, before any implementation.

Specifications this spec implements (the two templates are unsigned drafts; the Task 12b rule
they follow is the signed amendment `docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md`):
- `docs/decisions/2026-11-13-paper1-isolated-cell-sample-sizes-draft.md` (Task 12b rule)
- `docs/decisions/2026-11-13-paper1-mix2-weights-freeze-draft.md` (MIX2 algorithm, choices a–g)

Authority above both: `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` Task 12b / 12c,
`docs/specs/2026-11-09-paper1-workload-dataset-design.md` (MIX2 polarized algorithm).

## 0. Constraints (apply to all three deliverables)

1. No edits under `src/paper1/` or `analysis/main/` (guardrail 4). New code imports from them
   read-only.
2. No GPU, no download, no Docker, no network (guardrail 1). Tests use synthetic fixtures only.
3. No real run data is read during implementation or tests. Real pilot data are read only when the
   signed record is filled, by the frozen tool at a committed hash.
4. FINAL-split rows are refused, not filtered silently: any FINAL row reaching a tool's input is a
   hard error (exit 2) that names the run id. SELECTION rows are refused by the MIX2 writer;
   the 12b tool may read TRAIN and SELECTION pilot rows for variance only (draft §2 data rule).
5. Outputs are written once (`paper1.nvidia_raw_evidence.write_once`), with a provenance block:
   tool name, git commit, input file SHA-256s, the SHA-256 of the signed decision record whose
   rules the tool applied, and the exact argv.
6. Every rule choice listed in §5 is a constant in code with a comment citing the signed record
   section. A tool refuses to run (exit 3) if the record SHA-256 passed on the command line does
   not match the constant `SIGNED_RECORD_SHA256` frozen at implementation time. Pinned files
   (OD-R2, signed 2026-11-13, MIX2 rules record M-j): the 12b tool pins
   `docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md`; the MIX2 writer pins
   `docs/decisions/2026-11-13-paper1-mix2-rules-before-data.md`. Filled records are never pinned.
   `--rehearsal` runs on synthetic inputs without the check, output marked `"rehearsal": true`.

## 1. Deliverable (b): Task 12b sample-size tool

Location: `analysis/preregistered/sample_size_12b.py` + CLI `python -m
analysis.preregistered.sample_size_12b`. Tests: `tests/analysis/test_sample_size_12b.py`.

### 1.1 Inputs

- Pilot v3 campaign directory after `verify-copy` (receipt SHA-256 required as an argument).
- The v3 DEVELOPMENT and FINAL configs (read only) for (L, M) of every E1/E5 target cell (R7).
- Run selection: E1 cells P02–P05, both modes, seeds 11 and 47, status COMPLETE and raw
  evidence CAPTURED. Excluded runs are listed with reason (draft §2 row "Runs excluded").

### 1.2 Computation (implements `docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md`, option D)

Option D was chosen on 2026-11-13 because the registered rule needs a cluster-bootstrap CI over
R = 2 TRAIN runs, which `analysis/main/uncertainty.py` refuses (`INSUFFICIENT_CLUSTERS` below 3),
and because n cannot move the mean criterion in FIXED_LENGTH runs (amendment §1).

Per (pilot cell, mode), from per-completion service time S:

1. Within-run (R2, R4): per run mean, SD, CV, lag-1 autocorrelation in completion order; the
   source distribution = both runs' S divided by their own run median, pooled (~400 values).
2. Between-run (R6, reported only): CV of the two run means corrected by method of moments
   (σ²_b = max(0, Var(run means) − mean(σ²_w / n_run))); pooled over the 8 (cell, mode) rows with
   its df. Not used to choose n.
3. Projection (R3) for each n in {300, 500, 1000, 2000} and each target cell (P01–P06, H01, H02,
   S01, S02 via R7): K = 2,000 seeded draws of size n, p99 by `hyndman_fan_type7_quantile`;
   relative half-width = (q₀.₉₇₅ − q₀.₀₂₅)/2 of the K estimates over the source p99; computed
   (a) nonparametric and (b) from a lognormal MLE fit; used value = max(a, b), multiplied by
   √((1 + ρ̂₁)/(1 − ρ̂₁)) if |ρ̂₁| > 0.2 (R4). Seed 20261113, one stream per (cell, n, a|b).
4. Choose the smallest n with used value ≤ 10 % (R1); else 2,000 and `fallback: true` with the
   shortfall (R5). Seed 11 is listed at 2,000 in every cell (tail anchor), independent of R1.
5. NATURAL_EOS: no n is computed; the tool emits the 10 % repeat subset per (cell, split),
   stratified by family, seed 20261113 (R8).

### 1.3 Outputs

`sample-sizes-12b.json` (schema `p1a-sample-sizes-12b-v1`): inputs and exclusions, §3 table of the
draft (variance components), §4 table (projected half-widths per n, n chosen, fallback), the
NATURAL_EOS repeat subsets, provenance. A Markdown rendering of the two tables is printed so the
record can be filled by copy, not by hand computation. The tool does NOT edit configs; config
edits remain a separate reviewed commit after the record is signed.

### 1.4 Tests

- Projection accuracy: for a known lognormal and a known heavier-tailed (Pareto-tail mixture)
  within-run law, the projected p99 half-width at each n from a 400-value pilot fixture is
  compared with the true sampling half-width (simulated from the known law); the used value
  (max of a, b) is not below 0.8 × truth in ≥ 90 % of 200 seeded fixtures. The nonparametric
  projection alone is expected to under-state the heavy-tail case; the test records that rate.
- Between-run recovery (reporting only): known σ_b → corrected pooled CV_b within its 95 %
  chi-square interval in ≥ 90 % of 200 fixtures.
- Normalisation: a pure level shift between the two runs does not change the projection.
- R4: an AR(1) fixture with ρ = 0.5 triggers the inflation; ρ = 0 does not.
- Monotonicity: projected half-width non-increasing in n (within simulation noise bound).
- Decision logic: fixtures where the target is met at 300, at 1,000, and never (fallback).
- R8: subset size per (cell, split) = max(1, round(0.10 × prompts)), family proportions within
  rounding, byte-identical across runs.
- Mapping: P01→P02, P06→P05, H/S cells by (log L, log M) distance with tie to larger L.
- Guards: FINAL row → exit 2; record hash mismatch → exit 3; missing `verify-copy` receipt →
  exit 2; output file exists → refuse.
- Determinism: same inputs and seed → byte-identical JSON.

## 2. Deliverable (c): `mix2-weights.json` writer

Location: `analysis/workload/mix2_weights.py` (parallel to `mix1_weights.py`) + CLI. Tests:
`tests/analysis/workload/test_mix2_weights.py`.

### 2.1 Contract imposed by the production loader (verified by reading, not run)

`src/paper1/nvidia_workload.py` loads `mix2-weights.json` with `_load_mix1_weights` (lines
1475, 1863). Consequences that the writer must satisfy and that the draft does not yet reflect:

1. `schema_version` must be `"p1a-mix1-weights-v1"` (the MIX1 schema string), with
   `bindings.slice_manifest_sha256`, `bindings.labels_sha256` and a `family_shares_pool` dict.
2. `marks` must contain **exactly** the four marks `64|32`, `256|128`, `1024|256`, `4096|512`,
   each listing **every** non-EMPTY family (weights ≥ 0, sum 1 within 1e-9). The two chosen
   families get 0.5, all other non-EMPTY families 0.0.
3. Therefore "drop the mark" cannot be expressed without changing `src/paper1/` (not
   authorised). Signed rule M-d: one eligible family → 1.0; full tie → MIX1 weights.
4. A mark with zero non-EMPTY families is unreachable: `slice_p1a.mix1_weights` already raises,
   so the slice would not build (old 2g deleted, rule M-g).
5. The MIX2-specific provenance (input runs, medians, rule hash) cannot go inside the loaded file
   unless the loader tolerates extra keys. It ignores unknown top-level keys today (reads only
   the keys above), so a `mix2_provenance` key is allowed; a test pins this by loading the
   writer's output with the production `load_slice_assets` on a synthetic slice.

### 2.2 Computation

1. Input branch (M-a): from pilot TRAIN seed 11 E1 NATURAL_EOS run metadata and prompt ids
   only, count distinct prompts per (mark, non-EMPTY family); all ≥ 30 → pilot branch, else
   DEVELOPMENT TRAIN 11 + 29. The counts and the branch are written to the output **before** any
   N value is read (enforced by code order and a test). Runs whose manifest says SELECTION or
   FINAL are never opened; one passed explicitly → exit 2.
2. Join each completion to its prompt's family via the slice labels (counts only; vault rule 5:
   no vault id in the file or in messages).
3. Per (mark, family): distinct prompts, median N (cap-hit rows kept with N = cap, rule 2e),
   cap-hit share.
4. Families under 30 distinct prompts at a mark are ineligible (M-b, weight 0, still listed).
5. Lowest and highest by M-c (median, then mean N, then cap-hit share, then family index).
6. Degenerate marks by M-d (one eligible family → 1.0; full tie → MIX1 weights of that mark).
7. Write the file; print the template §4 table (median, n, mean N, cap-hit share) for the record.

### 2.3 Tests

- Synthetic slice + runs with known per-family N distributions → chosen pair and weights exact.
- Output loads through the production `load_slice_assets` with MIX2 present and
  `build-assets-v3` status changes from `BLOCKED_UNTIL_WEIGHTS` to `ENABLED` (in a temp tree).
- Rules M-b, M-c (each tie-break level, including the all-at-cap mark 64 case), M-d (single
  family; full tie → MIX1 weights), M-e cap-hit share reporting.
- M-a: branch flips at 29 vs 30 prompts; a test fixture whose N reader raises proves no N is
  read before the branch is written.
- Guards: SELECTION/FINAL run → exit 2; vault string anywhere in output → refuse; hash mismatch →
  exit 3; idempotent write refused.

## 3. Deliverable (a): end-to-end rehearsal on simulated data

Location: `analysis/rehearsal/` (new package) + CLI `python -m analysis.rehearsal.run
--out <tmpdir>`. Tests: `tests/analysis/test_rehearsal.py` (a fast configuration, < 60 s).

### 3.1 What it exercises

1. Generator with known truth: per (L, N) the service time S from a known family
   (lognormal / gamma / Weibull, each in turn) with known coefficients and dispersion; N from a
   known mixture per family; Poisson arrivals at the v3 nominal loads. Records are written in the
   same run-record schema the production analysis reads (so the loaders, not a shortcut, are
   tested), with campaign id `rehearsal-synthetic` and splits TRAIN / SELECTION / FINAL assigned
   by the v3 seed map.
2. Fit on TRAIN: `analysis.main.service_model.fit_service`, `analysis.main.length_model.fit_length`.
3. Family selection on SELECTION: `select_service_family`.
4. Queues: Q0 (`q0_mg1`) and Q1-serial (`simulate_scenario_serial`) on the synthetic FINAL cells;
   Q1-state only if the WP5 gate machinery can be exercised without real data, else reported
   "not evaluated" with the gate named (as the headline-items draft requires).
5. Evaluation: `analysis.main.evaluate.evaluate_final` on the synthetic FINAL split (synthetic
   data only; no real FINAL path is accepted — the CLI refuses any input path outside `--out`).
6. Display items: Table R and the two figures defined in
   `docs/decisions/2026-11-13-paper1-headline-display-items.md` (UNSIGNED draft), written as CSV
   + LaTeX + PDF/PNG into `--out`. No generator exists in the repo today (`results/tables` and
   `results/figures` are empty), so a minimal one is written here, under `analysis/reporting/`,
   reused later for real data.

### 3.2 Recovery checks (pass/fail, reported in `rehearsal-report.json`)

- Coefficients: each fitted coefficient within its 95 % interval of the truth in ≥ 90 % of R = 50
  seeded replications (coverage check, not a single-run tolerance).
- Family selection: true family chosen in ≥ 80 % of replications when the families are
  well-separated; the report also records the rate in a deliberately near-tie configuration (no
  threshold, descriptive).
- Q0 sanity: with exact known E[S], E[S²], `q0_mg1` matches Pollaczek–Khinchine to 1e-9.
- Q1-serial: simulated mean wait within 3 SE of P–K at ρ = 0.40 and 0.75 for M/G/1 truth.
- Verdict logic: a configuration where the truth equals the model returns PASS on Table R; one
  with a deliberately misspecified tail returns FAIL on p99 — so the verdict rule is shown able
  to fail.

### 3.3 What the rehearsal does not show

Engineering readiness only (guardrail 8). It says nothing about whether real S follows any
family, about real between-run variance, or about the Gap 1/6B/7/8B policies beyond what the
synthetic records encode.

## 4. Order of work after approval

1. (c) MIX2 writer — smallest, its contract is fully pinned by the loader.
2. (b) 12b tool.
3. (a) rehearsal + `analysis/reporting/`.
Each with TDD, `ruff`, the targeted tests, then `graphify update .`. One commit per deliverable.
Review per AGENTS.md (max 3 rounds).

## 5. Open decisions — must be signed in the templates BEFORE implementation

The tools hard-code these; leaving them open means choosing them in code.

| Id | Question | Why it matters | Proposal |
|---|---|---|---|
| OD-B1 | Rule form for Task 12b | R = 2 gives no cluster-bootstrap CI (`INSUFFICIENT_CLUSTERS`); n cannot move the mean criterion. | **Option D chosen in chat 2026-11-13**; written as amendment R1–R9 in `docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md`. **SIGNED 2026-11-13.** OD-B2–B6 of the first version are absorbed: R6 (correction, reported only), R3 (K draws, 2.5–97.5 % band, no median-over-designs), seed 11 no longer enters the projection, R8 (subset seed), R7 (mapping). |
| OD-M1 | Single eligible family / full tie at a mark | Loader requires all four marks. | **SIGNED 2026-11-13** as M-d (+ M-h: H3 unchanged, stricter if a mark is degenerate). |
| OD-M2 | Input set for the medians | N is near-deterministic at temperature 0; DEV adds prompts, not randomness. | **SIGNED 2026-11-13** as M-a (pilot if every (mark, family) ≥ 30 prompts, else DEV; decided on counts before N). |
| OD-M3 | Old 2g (zero-family mark) | Unreachable. | **SIGNED 2026-11-13**: deleted (M-g). |
| OD-M4 | All families tied (mark 64, all at cap) | Old 2c picked F1 as both lowest and highest. | **SIGNED 2026-11-13** as M-c tie-breaks + M-d full-tie rule. |
| OD-M5 | MIX2 pair chosen on TRAIN-prompt N; H3 measured partly on the same prompts | Mild winner's-curse bias in R_m. | **SIGNED 2026-11-13** as M-i: descriptive SELECTION-only R_m in Task 14. |
| OD-R1 | Headline display items draft is unsigned; the rehearsal implements it. | The rehearsal would freeze an unsigned presentation choice into code. | Sign it before deliverable (a), or the rehearsal produces only raw tables. |
| OD-R2 | What `SIGNED_RECORD_SHA256` pins | Filled records contain outputs. | **SIGNED 2026-11-13** as M-j: pin the two signed rule records (§0.6). |

## 6. Not verified

- The claim "no existing tool computes 12b or MIX2 weights" was checked by grep over `analysis/`,
  `src/`, `scripts/`, `environment/` (Python files) for `mix2.?weights`, `half.?width`,
  `between.?run`, `cluster.?bootstrap`, `completions.?per.?run`: only the gates and the shared
  bootstrap helpers in `analysis/main/uncertainty.py` matched. Not proven absent.
- The loader behaviour in §2.1 is read from code, not run.
- The run-record schema the rehearsal must emit has not been pinned yet; it is fixed in the
  implementation plan after this spec is approved.

## 7. Implementation notes for deliverable (a) (2026-11-13, after implementation)

Deviations from §3, each forced by what running the production chain showed:

1. No `analysis/reporting/` package: `analysis.main.evaluate.generate_reproducible_tables_and_figures`
   already exists (§3.1 item 6 was wrong). The rehearsal calls it and adds only the signed
   Table R / Figure R1 / R2 extraction (`analysis/rehearsal/headline.py`, SVG written directly;
   the project `.venv` has no numpy or matplotlib).
2. Runtime: `evaluate_final` and `select_service_family` score every observation with an online
   CRPS by adaptive Simpson over a mixture of up to M + 1 components. Measured on this Mac
   (one family, 10 rows each): about 0.02 s/row at M = 32, 0.27 at 128, 1.1 at 256, 4.5 at 512.
   The rehearsal therefore quantises simulated FINAL S to 10 ms (production caches CRPS by exact
   value) and uses small configs (`tiny`, `fast`); real S_ms data get no such reuse. A
   projection of the real DEVELOPMENT/FINAL runtime has not been made.
3. §3.2 coefficient coverage over 50 replications and the "verdict able to FAIL" configuration
   were not run as tests (runtime). Single-run recovery checks are reported instead; the
   misspecified-tail truth is available with `--misspecified-tail`.
4. Truth fixed during implementation: the latent length N* does not depend on the cap M (the
   signed Gap 1 assumption); a first version that made N depend on M was wrong and was replaced.

Production defects found (tests in `tests/analysis/test_rehearsal.py`, `xfail(strict=True)`):

- D-R1 `analysis/main/length_model.fit_length`: gradient descent (lr 0.15, max_iter 80) does
  not converge for long outputs; mean N predicted about 10 tokens where the truth is 24-140
  (with 60 TRAIN NATURAL rows per mark and `max_iter=2000`, `converged` is still False and mean N
  is 24.9 / 66.5 / 95.0 / 120.8 against a truth of 24.5 / 67.9 / 102.4 / 139.9; measured once,
  2026-11-13). `converged=False` is recorded but never refused. The reproducer test asserts
  convergence; the mean-N check compares with the empirical TRAIN mean, not the truth. The online
  service mean is then too small (Q0 mean T error about -91 % in the tiny run) and the
  oracle-online difference of Figure R2 would measure an optimiser failure, not output-length
  uncertainty.
- D-R2 `analysis/main/evaluate.py`: the v3 stratum key (model, stage, arrival mode, generation
  mode, rho[, transfer]) has no workload; FINAL MIX1 and MIX2 at rho 0.75 and 0.92 share it
  and are pooled. Table R cannot show MIX2 rows, and the MIX1 0.75 / 0.92 rows are contaminated.
- D-R3 report v3 has no B0 CRPS and no oracle-kernel queue prediction; signed Figure R2 cannot
  be drawn from it. The check searches the report's keys, so it turns green when they are added.

Review round 2 (2026-11-13) confirmed D-R1 to D-R3 and led to: the D-R1 reproducer asserts
convergence; the D-R3 check reads report keys instead of a constant; an evaluated Q1-state
verdict is no longer printed as "not evaluated"; pooled rows are left out of Figure R1 and named;
service checks use the frozen winning model; the Q0 check is labelled a unit check.

Fixing any of them touches `analysis/main/` (guardrail 4) and pinned release sources (v14 hash
cascade); D-R1 changes an estimator (Category B). Not done here.

Note (2026-11-13, before merge): the T12 audit
(`tests/test_nvidia_remediation_audit.py::test_t12_complete_test_collection_and_legacy_mac_mlx_suite_integrity`)
allows strict xfail only in `tests/analysis/test_measurement_integrity_reproducers.py`. The D-R1 to
D-R3 reproducers moved there (`TestRehearsalDefects`, FINAL runs at the 64|32 mark only, ~20 s);
`tests/analysis/test_rehearsal.py` keeps the end-to-end checks without markers.
