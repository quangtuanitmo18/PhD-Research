# Paper 1: v4 model layer — μ̂(c), L1 / L1-const, per-replication scoring, d₀ by definition, per-seed t interval, label-free MIX1, configs v4 — implementation spec (2026-11-14)

**Status: AUTHORISED FOR IMPLEMENTATION (2026-11-15).** DR-1 … DR-5 and A-1 are signed and committed
(`c0b7eb8`); the open questions of §7 are answered in
`docs/decisions/2026-11-14-paper1-v4-signature-record.md` §4, which names the items that may change
`analysis/main/` and `src/paper1/`. Apart from this paragraph the text is the draft as received
(source SHA-256 `287cda6406dae8c9d6351260217f85216eb0d1bee2d676f0560fa23bdb32c587`); the draft's
status paragraph follows for the record.

*Draft status: no code written; blocked until DR-1 … DR-5 and A-1 are SIGNED* (all dated
2026-11-14, `docs/decisions/2026-11-14-paper1-*.md`). Every item below changes an estimator, a
split, a threshold, a cell or a source digest, so CLAUDE.md guardrail 5 applies: signed records
first, then code. Items that touch `analysis/main/` or `src/paper1/` also need the explicit
authorisation of guardrail 4, naming the item numbers of this spec.

- Proposed branch: `feature/paper1-v4-model-layer`, created from `feature/paper1-v14-analysis-fixes`
  at `f0dab73` (the baseline read for this spec) or from the commit the researcher names.
- Stop point: researcher review of this spec and of §7 (open questions), then item-by-item
  authorisation. Do not roll into release v14 or any GPU step.
- Every code pointer below was checked by reading the file at `f0dab73`; the observed line and
  snippet are listed in Appendix A (101 pointers, all found). Line numbers will drift; the snippet
  is the anchor.

## 0. Problem

The signed v3 analysis cannot produce the v4 paper:

1. There is no L1 / L1-const model and no μ̂(c) estimator (a search of `src/`, `analysis/`,
   `scripts/` finds no birth–death or LPS code).
2. Simulated predictions of quantiles are quantiles of the 200 replications pooled together, with
   an inverse-ECDF estimator (`queue_models.py:209-214`, `:639-645`, `:846-852`), while the measured
   side uses Hyndman–Fan type 7 per run (`evaluate.py:111-120`). DR-2 §6 requires the per-replication
   metric with the same estimator, averaged over replications.
3. The single-number report rows use the first grid deadline (`evaluate.py:3013`, `:3340`), which
   is the 0.50 quantile, not the signed d₀ = 0.90 quantile; and the grid is stored as a sorted set
   without labels (`src/paper1/nvidia_calibration.py:326-330`), so d₀ cannot be selected by definition.
4. The FINAL interval is a two-stage bootstrap of a ratio of pooled metrics
   (`uncertainty.py:800-899`, `:994-1064`); DR-5 makes the per-seed t interval of the mean per-run
   error primary.
5. Hazard and service features include task-class indicators and the hazard includes ln C_adm
   (`length_model.py:127-148`, `service_model.py:709-731`); DR-3 removes them. The feature-policy
   descriptor lists `log1p_output_max_tokens`, which the code no longer uses
   (`service_model.py:1944`).
6. The slice and the MIX1 selector require family labels and exclude OTHER
   (`analysis/workload/slice_p1a.py:166-175`, `src/paper1/nvidia_workload.py:1243-1261`).
7. The contract accepts only FINAL seed sets (11, 29, 47) and (11, 29, 47, 61, 79)
   (`nvidia_contract.py:821-822`), requires TAIL at SELECTION for OPEN-DEV MIX1 at ρ ≥ 0.75
   (`:762-769`), has only campaign-level completion targets with ordinary ≥ 2 000 (`:843-844`), and
   the CLI accepts seeds (11, 29, 47) only (`cli.py:106`, `:115`).

## 1. Guardrails for the implementer (from CLAUDE.md and AGENTS.md)

- No GPU runs, downloads, Docker builds, pod rentals or billable actions (guardrail 1).
- Never merge, push to `main`, or modify Draft PR #2's branch (guardrail 2).
- Never modify frozen releases (v12, v13), `configs/nvidia-campaign-v2-*.toml`, the v3 configs,
  historical bundles or raw data (guardrail 3). v4 configs are new files.
- `analysis/main/` and `src/paper1/` only for the items the researcher authorises in chat
  (guardrail 4). Signed records before implementation (guardrail 5).
- Never change an expected value to make a test pass; known baseline failures are
  `@pytest.mark.xfail(strict=True, reason=...)` (guardrail 6).
- Never read or fit on FINAL; never fit on SELECTION (guardrail 7).
- Code, specs and commit messages in English; conventional prefixes as in the log
  (`feat(paper1): …`, `fix(paper1): …`, `docs(paper1): …`, `test(paper1): …`).
- After code changes, run `graphify update .` from the PhD root (AGENTS.md); if it does not finish,
  say so.
- Test commands (from `research/paper1-stochastic-service-queueing/`):
  `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>`;
  `.venv/bin/ruff check <files>`; `git diff --check`. Python 3.12 via `.venv` only. Report exact
  tests run and counts; never quote a historical pass count.
- At most three review rounds per item (AGENTS.md).

## 2. Numerical oracle

A standalone reference implementation, `paper1_reference_numerics.zip` ([paper1_reference_numerics.zip]({{artifact:027435af-5ce8-4ca5-895c-8307189d189d}});
report: [reference_numerics_report.md]({{artifact:34e325dc-1fd4-4b0b-8063-e5174413335f}})), is the numerical oracle for the unit tests of S1–S4 and S11 (μ̂(c), per-seed t interval and
verdicts, d₀ = q0.90, L1/L1-const and finite-window scoring, worlds W1–W3). It is a **partial**
oracle: it does not implement the N hazard,
CRPS family selection, ln ρ_nom, L0, H4, the mean-preservation rule or the open-loop sample-size
rule; tests for S5–S10 use hand-computed fixtures.
It contains μ̂(c), L1 and L1-const stationary formulas (π_n, Erlang mixture for W, tagged-request
CTMC with uniformization), Erlang C, the finite-window empty-start simulator, and the three
synthetic worlds W1–W3.

Rules:

1. The reference is **not imported** by production code or tests. Its outputs are exported once to
   JSON fixtures under `tests/analysis/fixtures/v4_reference/` with a manifest (SHA-256 of the zip,
   of each fixture, the reference version and the command used).
2. Tests compare production output with the fixtures at the tolerances stated per item (absolute
   for probabilities, relative for times; Monte Carlo comparisons at 2 MC standard errors).
3. A disagreement is investigated in both implementations; the fixture is never edited to match
   production (guardrail 6). If the reference is wrong, a new reference version is produced and its
   fixtures replace the old ones in a separate commit with the reason.
4. Until the link exists, S1–S4 tests that depend on fixtures are written but marked
   `xfail(strict=True, reason="v4 reference fixtures pending")`.

## 3. Items

Each item lists the files, the change, acceptance criteria and tests. "New" means a new file.

### S1. μ̂(c) estimator from engine event trajectories (DR-2 §2.1)

- **Files:** new `analysis/main/service_rate.py`; tests new `tests/analysis/test_service_rate.py`.
- **Input:** per run, the ordered admission events (`AdmissionEvent`, `src/paper1/vllm_admission.py:218-237`:
  `event_kind`, `monotonic_ns`, `clock_domain_id`, `running_ids`, `request_id`) plus the
  measurement-window bounds; the adapter (`analysis/adapter/`) supplies them.
- **Functions:**
  - `running_trajectory(events, window) -> list[(t_start_s, t_end_s, c)]` with the reconstruction
    gate R2.2: rebuilt count equals `len(running_ids)` at every event; unknown ids or a second clock
    domain raise `TrajectoryIntegrityError`.
  - `occupancy_counts(trajectory, events, K) -> {c: (D_c, tau_c_s)}` (R2.4: deaths are COMPLETED
    events at running count c just before the event; CANCELLED/FAILED end residence without a
    death; PREEMPTED is not a death).
  - `estimate_mu(counts_by_run, K) -> ServiceRateEstimate` pooling runs (R2.5), with
    `rel_se[c] = 1/sqrt(D_c)`, gate flags (R2.6, R2.7 needs λ̂_cap as an argument), raw and
    isotonic estimates (R2.8: weighted PAVA, weights τ_c, non-decreasing), interpolation for levels
    failing the gate (R2.9) with flags.
  - Split guard: `require_split(rows, "TRAIN")` semantics as in `length_model.py:23` — refuse
    SELECTION and FINAL input for estimation.
- **Acceptance:** on reference world W1 (known μ(c)), |μ̂(c) − μ(c)| ≤ 3 SE at every c and within 3 % of
  truth at the CL levels k ∈ {1, 2, 4, 8, 12, 16} for the fixture sample size (reference numerics,
  Finding R1: non-CL c get only D_c ≈ 300–900, so 3 % at every c is not achievable); raw values equal the fixture's D_c/τ_c to 1e-12 relative; PAVA output
  equals the fixture; a trajectory with a missing COMPLETED event fails the gate.
- **Tests:** reconstruction gate (unknown id, clock domain mix, count mismatch); preemption not a
  death; zero time at c = 0 excluded; pooling equals summed D and τ; isotonic on a hand case;
  FINAL/SELECTION refusal; W1 recovery (fixture).

### S2. Per-seed t interval as the primary FINAL interval (DR-5 §3)

- **Files:** `analysis/main/uncertainty.py` (near `IntervalSummary`, `:751`; `paired_bootstrap`,
  `:800`; `classify_interval`, `:902`); tests `tests/analysis/test_uncertainty.py`.
- **Change:**
  - `student_t_quantile(p, df)` in pure Python (the analysis lock has no SciPy): bisection on the
    t CDF computed with the regularized incomplete beta function (continued fraction).
  - `per_seed_t_interval(errors_by_run, *, policy) -> IntervalSummary`: point ē, bounds
    ē ± t_{0.975; q−1} s/√q, `n_clusters = q`; q < `min_clusters_for_decision` (3, `:24`, unchanged)
    → `INSUFFICIENT_CLUSTERS` with no bounds; q < 6 for a FINAL cell → flag `FEWER_THAN_SIX_RUNS`
    (non-blocking).
  - `UncertaintyPolicy` (`:142`) gains `primary_interval = "PER_SEED_T"` (validated constant) and
    `to_payload` includes it, so the policy digest changes; the bootstrap fields are unchanged.
  - `classify_interval` is reused as is (D6-A2 unchanged).
- **Acceptance:** `student_t_quantile(0.975, df)` equals 12.706204736174694, 4.302652729749462,
  2.7764451051977934, 2.5705818356363146 for df = 1, 2, 4, 5 within 1e-9; on a fixture of six
  per-run errors the bounds match the reference to 1e-12; `DEFAULT_MIN_CLUSTERS_FOR_DECISION`
  untouched.
- **Tests:** quantile values; symmetric errors → interval centred at 0; q = 2 → `INSUFFICIENT_CLUSTERS`;
  q = 3 and q = 6 bounds; payload round trip; old payload without the key is refused with a clear
  message (no silent default).

### S3. d₀ by definition (DR-5 R5.6; headline A2)

- **Files:** `src/paper1/nvidia_calibration.py` (`_compute_deadline_grid`, `:311-331`;
  `freeze_rates_and_deadlines`, `:333`); `analysis/main/service_model.py`
  (`_deadline_source_payload`, `:2853-2871`; `build_t10_evaluation_policy`, `:2893`);
  `analysis/main/evaluate.py` (`:3013`, `:3093-3094`, `_build_v3_rq_rows` `:3327`, `dk0` `:3340`,
  RQ4 rows `:3574-3727`); tests `tests/analysis/test_o2_deadline_binding.py`, `test_evaluation.py`.
- **Change:**
  - Calibration returns the labelled quantiles next to the grid:
    `deadline_quantiles_ms = {"q0.50": …, "q0.90": …, "q0.95": …, "2xq0.95": …}` (rounded as today);
    the grid stays the sorted set (no change to existing digests of v3 freezes; v4 freezes carry
    both). This touches `src/paper1/` and needs its own authorisation.
  - `deadline_source` accepts the extra key `deadline_quantiles_ms` (the exact-key check at
    `service_model.py:2858-2862` is extended for the v4 policy version only) and validates that
    every labelled value is in the grid.
  - `evaluate.py`: a single helper `primary_deadline_s(policy) -> float` returns
    `deadline_quantiles_ms["q0.90"] / 1000.0` and asserts membership in `effective_deadlines`;
    `d1` at `:3013` and `dk0` at `:3340` use it. The metric keys stay `deadline_<value>`; the row
    key name `deadline_d1_prob_*` (`:3093-3094`) is renamed `deadline_d0_prob_*` with the
    definition stored next to it (`"d0_definition": "DEADLINE_CAL_Q0_90"`).
  - A v3 policy without labels is refused for v4 reports (no fallback to index 0).
- **Acceptance:** with grid ms (210, 480, 530, 1060) and labels, the report's d₀ is 0.48 s; a policy
  whose `q0.90` value is not in the grid is refused; ms → s exactly once (D-E8 test: grid/1000 ==
  `deadlines_s`).
- **Tests:** label/grid mismatch refused; d₀ selected by label not by index (shuffle the label dict
  order); RQ4 rows use d₀; units test.

### S4. L1 and L1-const; finite-window scoring for every simulated model (DR-2 §2–§3, §6)

- **Files:** `analysis/main/queue_models.py` (`_empirical_quantile` `:209`; `derive_replication_seed`
  `:226`; `simulate_scenario_serial` `:520`; pooled quantiles `:639-645`; `simulate_scenario_state`
  `:682`; pooled quantiles `:846-852`); `analysis/main/evaluate.py` (queue ladder from `:1967`;
  `queue_model_specs` `:2422-2426`); `analysis/main/service_model.py` (`QueuePolicy` `:295`);
  tests `tests/analysis/test_queue_models.py`, `test_evaluation.py`.
- **Change (stationary, presentation and λ_max):**
  - `lps_stationary(lam, mu, K, tail_eps=1e-8) -> pi` with truncation; `lps_mean_T`, `lps_mean_W`;
    `lps_wait_ccdf(t)` (Erlang mixture); `lps_sojourn_cdf(d)` via the tagged-request CTMC of DR-2
    §2.2 and uniformization (truncation of b at the same 1e-8 rule; Poisson-term truncation error
    ≤ 1e-10 reported); `erlang_c(K, a)`, `mmk_wait_ccdf(t)`; `NoStationaryMean` when λ ≥ μ̂(K).
- **Change (finite window):**
  - `simulate_scenario_lps(scenario, mu, K, *, policy, deadlines_s, queue_model)` — empty start,
    planned offsets, departures at rate μ(min(n, K)), uniform choice among the min(n, K) in service,
    FCFS admission; `queue_model ∈ {"L1", "L1-const"}` (L1-const passes μ_n = min(n, K)·μ̂(K)/K);
    seeds by the existing `derive_replication_seed`; same `initial_condition_support` gate
    (Gap 8B).
  - Per-replication summary function `run_metrics(T, attempts, d_list) -> dict` shared with the
    measured side (mean, HF7 p95/p99 via `uncertainty.hyndman_fan_type7_quantile`, P(T ≤ d) with
    attempts as denominator, mean W, mean S). Point prediction = mean over replications for every
    simulated model (L1, L1-const, Q1-serial, Q1-state). The pooled `_empirical_quantile` values
    move to a `diagnostics` block. Simulated T above the request timeout counts as a miss and as
    unresolved (DR-2 R6.4, if signed).
  - `QueuePrediction` gains `per_replication` summaries (or their mean and MC SE per metric).
  - `evaluate.py`: add "L1" and "L1-const" to the ladder and to `queue_model_specs` for open-loop
    cells; Q0 stays; Q1-serial stays (L0 distribution, not in Table 3).
- **Acceptance:** stationary values equal the reference fixtures (probabilities 1e-9 absolute,
  times 1e-9 relative); exponential-mode simulation agrees with the CTMC within 2 MC SE on a long
  horizon; L1-const equals Erlang C; L1 with K = 1 equals M/M/1; Little's law within 2 MC SE;
  Q1-serial equals P-K within 2 MC SE; the WP5 G4 reproducer
  (`test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario`) still
  passes; W3 world: L1 `PASS` on mean and `FAIL` on p99 at 0.92 (fixture).
- **Tests:** each acceptance line; point prediction equals the mean of per-replication HF7 values
  (hand case with 3 replications); determinism by seed; unsupported initial condition → no number.

### S5. Feature sets: hazard L-only, no task class, ln ρ_nom candidate (DR-3 R3.5–R3.7, DR-2 R4.3–R4.4)

- **Files:** `analysis/main/length_model.py` (`_raw_hazard_features` `:127-148`; `fit_length` `:151`;
  `dim_non_intercept` `:192`; `pmf` `:335`); `analysis/main/service_model.py` (`_COMPLEXITY_RANK`
  `:86-95`; `_feature_vector` `:709-731`; `_design_matrix` `:824`; `build_default_feature_policy`
  `:1924-1975`); `analysis/main/evaluate.py` (online scoring callers); tests `test_length_model.py`,
  `test_service_models.py`, `test_selection_input_contract.py`.
- **Change:**
  - Hazard features = [ln(1+n), ln(1+L)]; remove ln C_adm and task one-hots; `pmf` no longer reads
    `z["c_adm"]` or `task_class`.
  - Side check (R3.7): `fit_length_augmented(train)` with ln(1+M) and ln C_adm added, fitted on TRAIN;
    `score_hazard_on_selection(model, selection)` returns coefficients, Wald 95 % intervals and the
    per-row log score difference; never used by `freeze_models`.
  - Service features: remove task one-hots; add the optional `log_rho_nom` column behind
    `uses_rho_nom`; new family variants (`lognormal_rho`, `gamma_rho`, `weibull_rho`, and with `_q`)
    ranked above their base in `_COMPLEXITY_RANK`. `log_rho_nom` is read from the row's planned
    `rho_target`; rows without it are refused for `_rho` candidates (DR-2 R4.4 item 1, if signed).
  - Mean-preservation check (reference numerics, Finding R4): for every frozen kernel, report on
    SELECTION the ratio Ê[S]_pred / Ē[S]_obs with a 95 % interval (per-seed t); pre-declared action
    (a few % bias in E[S] is amplified by 1/(1−ρ)): a family whose interval is not inside [0.97, 1.03]
    is ineligible and selection takes the best-CRPS eligible family; if none is eligible, apply a
    Duan (1983) smearing mean correction estimated on TRAIN only and re-check on SELECTION; if it
    still fails, M3 is marked `NOT_QUALIFIED` (descriptive only, excluded from H2). The rule is
    recorded in the freeze receipt; SELECTION is never used to estimate the correction.
  - `log_rho_nom` at prediction time is clamped to the TRAIN range [ln 0.40, ln 0.92] (FINAL 0.20
    is outside the OPEN-DEV loads); the clamp is declared before pilot and reported.
  - `build_default_feature_policy` lists exactly the fitted features (fix `log1p_output_max_tokens`
    at `:1944`); `AnalysisContract.schema_version` bumped.
- **Acceptance:** a fitted model's weight vector length equals the policy's feature count; a model
  frozen with v3 contracts is refused by the v4 loader with a clear message; information-boundary
  tests extended: `log_rho_nom` admissible, `wait_s`/`total_s`/future state still forbidden
  (`service_model.py:83-85` unchanged).
- **Tests:** feature vectors by hand; pmf sums to 1 and is independent of c_adm; side check refuses
  SELECTION as training input; `_rho` candidates refused on rows without `rho_target`.

### S6. Configs v4 and contract changes (DR-4 §1–§2, §6)

- **Files:** new `configs/nvidia-campaign-v4-{pilot,dev,main,final}.toml` (written from the v3 files,
  which stay untouched); `src/paper1/nvidia_contract.py` (`SamplingClass` `:63-65`; `CellConfig`
  `:160-181`; `_requires_dev_tail` `:762-769`; seed checks `:815-822`; ordinary target check
  `:843-844`); `src/paper1/cli.py` (`:106`, `:115`); tests under `tests/` for the contract.
- **Change:**
  - Schema 1.3.0: per-cell `completion_target` / `attempt_budget` (needed for CL-MIX1 1 000/2 000,
    E1-min 500/run per DR-4 R4.0, E3 per R4.8, E6 2 000/run), validated against the record's values;
  - New arrival mode `GAMMA_RENEWAL` with `interarrival_shape` (> 0; E6 uses 0.5) for cell E6 (DR-4 R4.9b):
    inter-arrival times Gamma(shape α, scale 1/(α·λ)) so the mean is 1/λ; schedule seed stream keyed by
    the cell id. Tests: on 10⁵ draws the sample mean is within 1 % of 1/λ and the sample SCV within
    3 % of 1/α; α = 1 passes a Kolmogorov–Smirnov test against the exponential law; Poisson cells
    keep their current schedules unchanged (digest test).
  - Every v4 serving block keeps `prefix_cache = false` (as in all v1–v3 configs); a v4 config with
    prefix caching enabled is refused (repeated FINAL prompts would otherwise skip prefill). campaign-level `[sampling]`
    kept for older schemas.
  - Stages `CL-MIX1`, `CL-MIX1-3B`, `OPEN-DEV-3B`; CL-MIX1 k = 1 as SEQUENTIAL + MIX1 (DR-4 R4.2);
    E2, E4, MIX2 and E5 S01–S04 absent.
  - FINAL seed set (11, 29, 47, 83, 89, 97) for v4 FINAL configs (if R4.3 is signed); DEV seeds
    unchanged; CLI seed choices follow the config's seed list instead of a literal tuple.
  - `_requires_dev_tail` returns False for v4 (no TAIL at SELECTION).
- **Acceptance:** v4 configs load and validate; run counts and completion ceilings computed from the
  configs equal DR-4 §1 (109 runs, 278 000 before R4.8); v2/v3 configs still validate unchanged
  (their digests unchanged); a v4 config with a seed outside the record is refused.
- **Tests:** count test; each refusal; v3 regression.

### S7. Label-free MIX1 slice and selector (DR-3 R3.1–R3.4, R3.12)

- **Files:** `analysis/workload/slice_p1a.py` (`draw_slice` `:113`; OTHER exclusion `:166-175`;
  `mix1_weights` `:259`); `analysis/workload/slice_pack.py`; `src/paper1/nvidia_workload.py`
  (`_select_mix_v2` `:1243-1261`; `_selector_v2` `:1273-1283`); tests under `tests/analysis/workload/`.
- **Change:**
  - `draw_slice(..., labels=None, mode="LABEL_FREE")`: cells keyed (L, split); OTHER and unlabelled
    prompts included; `excluded` counts only `l_tokens_none` and `out_of_bin`; manifest records the
    mode; `labels_sha256` binding optional in this mode.
  - Coverage report adds distinct prompts per (mark, split) and the R3.12 gate (≥ 200 in TRAIN per
    MIX1 mark), and the R3.3 floor (≥ 64 per (bin, split)).
  - `_select_mix_label_free`: mark uniform (existing `_mark_for`), prompt from the (L, split) cell
    in seeded order, cycling; no family draw. `_selector_v2` dispatches on the slice mode.
  - Repeat subset for N reproducibility (R3.11) at every open-loop load.
- **Acceptance:** on a synthetic pool, the label-free slice contains OTHER prompts; the selector
  never reads a family; the 4096 TRAIN count reported equals the slice's cell size; the labelled
  mode still reproduces existing tests byte for byte.
- **Tests:** OTHER included; no labels file needed; gate failure reported; determinism; FINAL rows
  present but never printed (existing review focus of the slice plan).

### S8. Pilot v4 and per-run measurement checks (DR-4 §4, §7)

- **Files:** `configs/nvidia-campaign-v4-pilot.toml`; `src/paper1/nvidia_commands.py` (per-run
  Prometheus sampling, today only in `run_poisson_probe` `:2422`, `:2515-2520`);
  `analysis/adapter/` (offline checks); new `analysis/preregistered/measurement_checks_v4.py`.
- **Change:** per-run KV peak sampling; offline checks M1 (W + S = T within 1 µs on `W_ms`, `S_ms`,
  `T_ms`), M2 (preemption counts, `nvidia_runtime.py:4303`), M4 (generator lag p99 from
  `client_send_ns` minus planned offset), M6 (trajectory gate, reuse S1), M7 (count of observations
  that hit the cap fallback at `nvidia_runtime.py:4366-4380`), M8 (N repeatability), M9 (unresolved
  share). Pilot additions: CL-MIX1 k ∈ {1, 4, 16} × seeds 11, 47 × 200; two long runs ≈ 5 000 at
  0.75 (seed 11) and 0.92 (seed 47).
- **Acceptance:** each check produces a JSON report on the rehearsal tree; a synthetic run with
  W + S − T = 2 µs fails M1; the pilot config counts ≈ 39 runs.
- **Tests:** one per check with a passing and a failing synthetic run.

### S9. Coverage gates and open-loop sample-size tool (DR-4 §5–§6)

- **Files:** new `analysis/preregistered/coverage_gates_v4.py`, new
  `analysis/preregistered/sample_size_open_loop.py` (modelled on `sample_size_12b.py`, e.g.
  `projected_half_width` `:127`, `SIGNED_RECORD_SHA256` pinning); tests new.
- **Change:** gates of DR-4 §5 on TRAIN rows (C_adm levels, μ̂ precision, hazard support, distinct
  prompts) with the top-up suggestion; IACT by batch means; moving-block bootstrap projection
  (if R4.7 is signed); R4.8 floors; R4.9 cap rule. Pins the SHA-256 of the signed DR-4.
- **Acceptance:** on an AR(1) series with known τ the IACT estimate is within 10 %; the chosen n
  never falls below the floors; total ≤ 220 000 or the declared rule is applied and reported.
- **Tests:** IACT; projection monotone in n; floors; cap; record pin mismatch refused.

### S10. Evaluation: per-run error estimand, verdicts, RQ labels (DR-5 §1–§4, DR-1 §2)

- **Files:** `analysis/main/evaluate.py` (`evaluate_final` `:1247`; `_evaluate_deadline_metric`
  `:1006`; `_build_v3_rq_rows` `:3327`); `analysis/main/uncertainty.py`
  (`evaluate_near_zero_or_relative_metric` `:994`; `evaluate_tail_p99_metric` `:1157`).
- **Change:** per run, compute measured metrics with `run_metrics` (S4) and the model's per-run
  prediction; e_r per DR-5 R5.1–R5.2; primary interval S2; verdict by `classify_interval` with the
  existing blocking flags; the bootstrap result stored as `sensitivity`. Paired per-run differences
  for H2, H4, RQ3. Report labels renamed to DR-1 §2 (RQ1 calibration … RQ4 external validation),
  with a mapping block; E4 rows removed for v4.
- **Acceptance:** on the rehearsal truth, every Table 3 cell has a verdict, an interval and the
  sensitivity block; the per-run errors in the report recompute exactly from the per-run metrics;
  no FINAL row is read before the freeze receipt verifies (existing spy tests pass).
- **Tests:** estimand by hand (two runs); near-zero rule per (cell, metric); labels grep test (no
  old mapping left in v4 output).

### S11. Synthetic worlds W1–W3 and verification suite (D-G1, D-G2)

- **Files:** `analysis/rehearsal/` (`truth.py` `Truth` `:35`; `pipeline.py`; `v3_tree.py`); tests
  `tests/analysis/test_rehearsal.py`.
- **Change:** three truths that write engine-format data (request rows and admission event logs):
  W1 LPS birth–death with known μ(c) and exponential work; W2 K slots with service drawn at admission
  from a known kernel; W3 LPS with lognormal N. The full chain runs end to end through the adapter
  and produces Tables 3–4 and Figs. 2–6 (A-1) with units and labels.
- **Acceptance:** W1 μ̂ within 3 SE (3 % at CL levels) and L1 `PASS`; W2 M3 `PASS`; W3 L1 `PASS` mean, `FAIL` p99 at 0.92;
  all D-G2 checks within 2 MC SE; outputs match the reference fixtures where defined.
- **Tests:** one per world (slow tests marked as the repo does today).

## 4. Commit order

Each commit: its tests + affected suites, `ruff check`, `git diff --check`; English message;
report commit hash and counts.

1. `test(paper1): v4 reference fixtures and manifest` (S0; fixtures-dependent tests xfail strict
   until present).
2. `feat(paper1): per-seed t interval (Ibragimov-Mueller) as primary FINAL interval` (S2).
3. `feat(paper1): L1 and L1-const stationary formulas and tagged-request CTMC` (S4 stationary).
4. `feat(paper1): finite-window LPS simulator and per-replication scoring for all simulated models` (S4 rest).
5. `feat(paper1): service-rate estimator mu_hat(c) from engine trajectories` (S1).
6. `feat(paper1): v4 feature sets - L-only hazard, no task class, ln rho_nom candidate` (S5).
7. `feat(paper1): primary deadline d0 selected by definition (q0.90)` (S3; the `src/paper1` part
   only with its authorisation).
8. `feat(paper1): v4 evaluation - per-run errors, L1/L1-const ladder, RQ labels` (S10).
9. `feat(paper1): v4 coverage gates and open-loop sample-size tool` (S9).
10. `feat(paper1): label-free MIX1 slice and selector` (S7).
11. `feat(paper1): campaign v4 configs and contract schema 1.3.0` (S6).
12. `feat(paper1): pilot v4 measurement checks` (S8).
13. `test(paper1): synthetic worlds W1-W3 end-to-end rehearsal` (S11).
14. `graphify update .` from the PhD root; record whether it finished.

## 5. Global acceptance

- The full suite (≈ 2 350 tests, 3–6 minutes per large suite) runs on Python 3.12; the report
  states passed / failed / xfailed counts and the exact command.
- Every new numerical function agrees with the reference fixtures at the stated tolerance.
- No FINAL read before freeze; no SELECTION fit (spy tests).
- v2/v3 configs, releases v12/v13 and their digests unchanged.

## 6. Not in scope

Release v14, any GPU action, the manuscript, MIX2 tooling, E4, Model B, the sample-size record
values (signed after the pilot), the freeze record.

## 7. Open questions for the researcher before implementation

1. Which DR choices marked [OPEN]/[PROPOSED] are signed as written (DR-2 R2.3, R2.6, R2.9, R4.4,
   R6.4; DR-4 R4.2, R4.3, R4.7, R4.9; DR-5 R5.2, §4 level, §5, R5.8; A-1 Рис. 3).
2. Authorisation scope: which of S1–S11 may touch `analysis/main/` and which may touch `src/paper1/`
   (S3 calibration labels, S6 contract, S8 sampling).
3. Whether the KV peak sampling (S8) may change the runner (it affects the measurement path and the
   release digest).
4. The reference zip link and version to pin.

## Appendix A. Code pointers verified by reading (baseline `f0dab73`, 2026-11-14)

Method: each pointer was checked by reading the file and finding the quoted snippet within the
stated line range (script output `pointer_check.json`). Status VERIFIED = snippet found at the
line shown; nothing was run, imported or edited in the repository for this check.

| # | File | Range checked | Found at | Observed snippet | Status |
|---|---|---|---|---|---|
| P01 | `analysis/main/evaluate.py` | 3013 | 3013 | `d1 = float(effective_deadlines[0]) if effective_deadlines else 1.0` | VERIFIED |
| P02 | `analysis/main/evaluate.py` | 3093-3094 | 3093 | `"deadline_d1_prob_lower": deadline_prob_lower,` | VERIFIED |
| P03 | `analysis/main/evaluate.py` | 3327 | 3327 | `def _build_v3_rq_rows(` | VERIFIED |
| P04 | `analysis/main/evaluate.py` | 3340 | 3340 | `dk0 = f"{float(effective_deadlines[0]):.6f}" if effective_deadlines else "0.500000"` | VERIFIED |
| P05 | `analysis/main/evaluate.py` | 3574-3577 | 3574 | `# 4. RQ4a: external3b E5 ZERO_SHOT -> deadline_{dk0}` | VERIFIED |
| P06 | `analysis/main/evaluate.py` | 3670 | 3670 | `# 5. RQ4b: external3b E5 CALIBRATED -> deadline_{dk0}` | VERIFIED |
| P07 | `analysis/main/evaluate.py` | 1247 | 1247 | `def evaluate_final(` | VERIFIED |
| P08 | `analysis/main/evaluate.py` | 1261-1278 | 1278 | `effective_deadlines = frozen_deadlines` | VERIFIED |
| P09 | `analysis/main/evaluate.py` | 111-120 | 114 | `pos = q * (len(sorted_vals) - 1)` | VERIFIED |
| P10 | `analysis/main/evaluate.py` | 1006 | 1006 | `def _evaluate_deadline_metric(` | VERIFIED |
| P11 | `analysis/main/evaluate.py` | 1967-1968 | 1967 | `# Queue ladder: strictly driven by QueueScenario (planned schedule + S0 / service+length models), NE` | VERIFIED |
| P12 | `analysis/main/evaluate.py` | 2422-2426 | 2422 | `queue_model_specs: tuple[tuple[str, str, str], ...] = (` | VERIFIED |
| P13 | `analysis/main/evaluate.py` | 2423 | 2423 | `("Q0", "q0_by_run", "STATIONARY_MEAN"),` | VERIFIED |
| P14 | `analysis/main/uncertainty.py` | 24 | 24 | `DEFAULT_MIN_CLUSTERS_FOR_DECISION = 3` | VERIFIED |
| P15 | `analysis/main/uncertainty.py` | 31-36 | 34 | `"p99": 0.20,` | VERIFIED |
| P16 | `analysis/main/uncertainty.py` | 38-43 | 39 | `"reference_cutoff_s": 0.001,` | VERIFIED |
| P17 | `analysis/main/uncertainty.py` | 45-49 | 47 | `"min_completions_per_run": 10000,` | VERIFIED |
| P18 | `analysis/main/uncertainty.py` | 142 | 142 | `class UncertaintyPolicy:` | VERIFIED |
| P19 | `analysis/main/uncertainty.py` | 226-229 | 228 | `f"min_clusters_for_decision must equal {DEFAULT_MIN_CLUSTERS_FOR_DECISION}, got {self.min_clusters_f` | VERIFIED |
| P20 | `analysis/main/uncertainty.py` | 729 | 729 | `def hyndman_fan_type7_quantile(values: Sequence[float], q: float) -> float:` | VERIFIED |
| P21 | `analysis/main/uncertainty.py` | 751 | 751 | `class IntervalSummary:` | VERIFIED |
| P22 | `analysis/main/uncertainty.py` | 800 | 800 | `def paired_bootstrap(` | VERIFIED |
| P23 | `analysis/main/uncertainty.py` | 833 | 833 | `if k < pol.min_clusters_for_decision:` | VERIFIED |
| P24 | `analysis/main/uncertainty.py` | 869-870 | 870 | `flags.append("FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED")` | VERIFIED |
| P25 | `analysis/main/uncertainty.py` | 902 | 902 | `def classify_interval(` | VERIFIED |
| P26 | `analysis/main/uncertainty.py` | 994 | 994 | `def evaluate_near_zero_or_relative_metric(` | VERIFIED |
| P27 | `analysis/main/uncertainty.py` | 1022-1023 | 1023 | `near_zero_ref = bool(obs_full is not None and abs(obs_full) < cutoff_s)` | VERIFIED |
| P28 | `analysis/main/uncertainty.py` | 1060-1064 | 1064 | `return (float(p) - float(o)) / float(o)` | VERIFIED |
| P29 | `analysis/main/uncertainty.py` | 1157 | 1157 | `def evaluate_tail_p99_metric(` | VERIFIED |
| P30 | `analysis/main/uncertainty.py` | 1219-1224 | 1219 | `min_tail_comp = int(pol.tail["min_completions_per_run"])` | VERIFIED |
| P31 | `analysis/main/queue_models.py` | 28-32 | 30 | `max_supported_c_adm: int = 16` | VERIFIED |
| P32 | `analysis/main/queue_models.py` | 209-214 | 213 | `idx = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))` | VERIFIED |
| P33 | `analysis/main/queue_models.py` | 226 | 226 | `def derive_replication_seed(` | VERIFIED |
| P34 | `analysis/main/queue_models.py` | 239 | 239 | `def mg1_mean(lambda_: float, ES: float, ES2: float) -> float:` | VERIFIED |
| P35 | `analysis/main/queue_models.py` | 354 | 354 | `def simulate_serial(` | VERIFIED |
| P36 | `analysis/main/queue_models.py` | 409 | 409 | `def simulate_state(` | VERIFIED |
| P37 | `analysis/main/queue_models.py` | 520 | 520 | `def simulate_scenario_serial(` | VERIFIED |
| P38 | `analysis/main/queue_models.py` | 639-645 | 645 | `p99_total_s=_empirical_quantile(pooled_totals, 0.99),` | VERIFIED |
| P39 | `analysis/main/queue_models.py` | 682 | 682 | `def simulate_scenario_state(` | VERIFIED |
| P40 | `analysis/main/queue_models.py` | 843-852 | 852 | `p99_total_s=_empirical_quantile(pooled_totals, 0.99),` | VERIFIED |
| P41 | `analysis/main/queue_models.py` | 626-629 | 628 | `rep_miss_by_d[d_key].append(sum(1 for t_val in totals if t_val > d_val) / n_m)` | VERIFIED |
| P42 | `analysis/main/length_model.py` | 127-148 | 144 | `math.log(max(1, c_adm)),` | VERIFIED |
| P43 | `analysis/main/length_model.py` | 146-147 | 146 | `for tc in task_classes:` | VERIFIED |
| P44 | `analysis/main/length_model.py` | 151 | 151 | `def fit_length(` | VERIFIED |
| P45 | `analysis/main/length_model.py` | 192 | 192 | `dim_non_intercept = 3 + len(cfg.task_classes)` | VERIFIED |
| P46 | `analysis/main/length_model.py` | 335 | 335 | `def pmf(` | VERIFIED |
| P47 | `analysis/main/service_model.py` | 86-95 | 92 | `"lognormal_q": 3,` | VERIFIED |
| P48 | `analysis/main/service_model.py` | 295 | 295 | `class QueuePolicy:` | VERIFIED |
| P49 | `analysis/main/service_model.py` | 301-303 | 301 | `mc_replications: int = 200` | VERIFIED |
| P50 | `analysis/main/service_model.py` | 709-731 | 726 | `for tc in task_classes:` | VERIFIED |
| P51 | `analysis/main/service_model.py` | 824 | 824 | `def _design_matrix(` | VERIFIED |
| P52 | `analysis/main/service_model.py` | 1924-1957 | 1944 | `"log1p_output_max_tokens",` | VERIFIED |
| P53 | `analysis/main/service_model.py` | 2344 | 2344 | `def select_s0_training_rows(` | VERIFIED |
| P54 | `analysis/main/service_model.py` | 2372-2380 | 2376 | `if str(arr_mode) != "SEQUENTIAL":` | VERIFIED |
| P55 | `analysis/main/service_model.py` | 2796-2812 | 2805 | `s0_svc, support_set = _validate_t9_s0_identity_payload(s0_identity)` | VERIFIED |
| P56 | `analysis/main/service_model.py` | 2815 | 2815 | `def deadlines_s_from_calibration_grid_ms(grid_ms: Sequence[float]) -> tuple[float, ...]:` | VERIFIED |
| P57 | `analysis/main/service_model.py` | 2853-2862 | 2860 | `"model_id", "deadline_grid_ms", "scenario_freeze_sha256"` | VERIFIED |
| P58 | `analysis/main/service_model.py` | 2893 | 2893 | `def build_t10_evaluation_policy(` | VERIFIED |
| P59 | `src/paper1/nvidia_calibration.py` | 311 | 311 | `def _compute_deadline_grid(dl_run: DeadlineCalibrationRun) -> tuple[float, ...]:` | VERIFIED |
| P60 | `src/paper1/nvidia_calibration.py` | 326-330 | 329 | `grid = tuple(sorted({round(q50, 6), round(q90, 6), round(q95, 6), round(2.0 * q95, 6)}))` | VERIFIED |
| P61 | `src/paper1/nvidia_calibration.py` | 333 | 333 | `def freeze_rates_and_deadlines(` | VERIFIED |
| P62 | `src/paper1/nvidia_calibration.py` | 1197 | 1197 | `DEADLINE_CAL_RHO = 0.40` | VERIFIED |
| P63 | `src/paper1/nvidia_contract.py` | 762-769 | 762 | `def _requires_dev_tail(cell: CellConfig, is_v3: bool) -> bool:` | VERIFIED |
| P64 | `src/paper1/nvidia_contract.py` | 815-822 | 821 | `if expected_mode is ContractMode.FINAL and config.seeds not in {(11, 29, 47), (11, 29, 47, 61, 79)}:` | VERIFIED |
| P65 | `src/paper1/nvidia_contract.py` | 817-818 | 817 | `if expected_mode is ContractMode.PILOT_ONLY and config.seeds != (11, 47):` | VERIFIED |
| P66 | `src/paper1/nvidia_contract.py` | 823-834 | 826 | `"vLLM", "0.25.0", "vllm/vllm-openai:v0.25.0", "BF16", 1, 1, 1, 8192, 16, 8192,` | VERIFIED |
| P67 | `src/paper1/cli.py` | 106 | 106 | `inventory.add_argument("--seed", type=int, choices=(11, 29, 47), required=True)` | VERIFIED |
| P68 | `src/paper1/cli.py` | 115 | 115 | `live.add_argument("--seed", type=int, choices=(11, 29, 47), required=True)` | VERIFIED |
| P69 | `src/paper1/vllm_admission.py` | 218-237 | 225 | `running_ids: tuple[str, ...]` | VERIFIED |
| P70 | `src/paper1/vllm_admission.py` | 62-72 | 71 | `_TERMINAL_EVENT_KINDS = frozenset({"COMPLETED", "CANCELLED", "FAILED"})` | VERIFIED |
| P71 | `src/paper1/nvidia_runtime.py` | 4300-4303 | 4303 | `"preemption_count": qr.preemption_count,` | VERIFIED |
| P72 | `src/paper1/nvidia_runtime.py` | 4366-4380 | 4373 | `out_max` | VERIFIED |
| P73 | `src/paper1/nvidia_commands.py` | 2422 | 2422 | `def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:` | VERIFIED |
| P74 | `src/paper1/nvidia_commands.py` | 2515-2520 | 2518 | `"vllm:gpu_cache_usage_perc",` | VERIFIED |
| P75 | `src/paper1/nvidia_workload.py` | 1243-1261 | 1243 | `def _select_mix_v2(` | VERIFIED |
| P76 | `src/paper1/nvidia_workload.py` | 1273-1283 | 1273 | `def _selector_v2(` | VERIFIED |
| P77 | `analysis/workload/slice_p1a.py` | 31-39 | 38 | `4096: (3072, 5461),` | VERIFIED |
| P78 | `analysis/workload/slice_p1a.py` | 40-44 | 41 | `SPLIT_SHARES: Final = (("TRAIN", 0.30), ("SELECTION", 0.30), ("FINAL", 0.30), ("WARMUP", 0.10))` | VERIFIED |
| P79 | `analysis/workload/slice_p1a.py` | 113 | 113 | `def draw_slice(` | VERIFIED |
| P80 | `analysis/workload/slice_p1a.py` | 140-155 | 150 | `split_of_unit = balanced_assign(unit_sizes, shares=SPLIT_SHARES, seed=SPLIT_SEED)` | VERIFIED |
| P81 | `analysis/workload/slice_p1a.py` | 166-175 | 166 | `if family == "OTHER":` | VERIFIED |
| P82 | `analysis/workload/slice_p1a.py` | 259 | 259 | `def mix1_weights(` | VERIFIED |
| P83 | `analysis/preregistered/sample_size_12b.py` | 127 | 127 | `def projected_half_width(` | VERIFIED |
| P84 | `analysis/rehearsal/truth.py` | 35 | 35 | `class Truth:` | VERIFIED |
| P85 | `configs/nvidia-campaign-v3-final.toml` | 1-10 | 4 | `seeds = [11, 29, 47]` | VERIFIED |
| P86 | `configs/nvidia-campaign-v3-main.toml` | 56-62 | 59 | `tail_completion_target = 10000` | VERIFIED |
| P87 | `analysis/main/service_model.py` | 1462 | 1462 | `def sample_service(` | VERIFIED |
| P88 | `analysis/main/evaluate.py` | 1109 | 1109 | `def _q1_serial_oracle_kernel_prediction(` | VERIFIED |
| P89 | `analysis/main/length_model.py` | 23 | 23 | `def require_split(rows: Sequence[Mapping[str, Any]], expected: str, *, caller: str) -> None:` | VERIFIED |
| P90 | `analysis/main/service_model.py` | 83-85 | 83 | `_FORBIDDEN_FEATURES = frozenset(` | VERIFIED |
| P91 | `src/paper1/nvidia_contract.py` | 63-65 | 63 | `class SamplingClass(str, Enum):` | VERIFIED |
| P92 | `src/paper1/nvidia_contract.py` | 160-181 | 160 | `class CellConfig:` | VERIFIED |
| P93 | `src/paper1/nvidia_contract.py` | 843-844 | 843 | `config.sampling.ordinary_completion_target < 2000` | VERIFIED |
| P94 | `src/paper1/nvidia_contract.py` | 873-875 | 873 | `if cell.arrival_mode in {ArrivalMode.SEQUENTIAL, ArrivalMode.CLOSED_LOOP}:` | VERIFIED |
| P95 | `src/paper1/nvidia_workload.py` | 1243-1255 | 1254 | `target, output = _mark_for(run, mark_rng)` | VERIFIED |
| P96 | `src/paper1/nvidia_runtime.py` | 4300-4302 | 4300 | `"W_ms": qr.W_ms,` | VERIFIED |
| P97 | `src/paper1/nvidia_calibration.py` | 1710 | 1710 | `def dispatch_scheduled_requests(` | VERIFIED |
| P98 | `analysis/main/service_model.py` | 2858-2864 | 2863 | `"deadline_source must have exactly model_id, deadline_grid_ms, scenario_freeze_sha256"` | VERIFIED |
| P99 | `tests/analysis/test_measurement_integrity_reproducers.py` | 514 | 514 | `def test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario(` | VERIFIED |
| P100 | `tests/analysis/test_measurement_integrity_reproducers.py` | 1032 | 1032 | `class TestWp5ActivationCondition:` | VERIFIED |
| P101 | `src/paper1/nvidia_workload.py` | 3061 | 3061 | `def _mark_for(run: RunPlan, rng: random.Random) -> tuple[int, int]:` | VERIFIED |

Not verified (UNVERIFIED) and to be checked during implementation:

- Whether the S0 support set keys use the per-prompt `input_tokens` or the mark target L for real
  prompts (`service_model.py:2796-2812` reads `(generation_mode, input_tokens, output_max_tokens)`); if
  per-prompt, FINAL MIX1 attempts with unseen L would be unsupported for L0.
- Whether a CLOSED_LOOP or SEQUENTIAL cell with `workload_id = "MIX1"` passes every contract and
  inventory check (`nvidia_contract.py:873-885` and `nvidia_workload.py:1273-1283` suggest yes; the
  full path was not traced).
- Whether vLLM 0.25.0 counts EOS in `completion_tokens` (DR-3 R3.10).
- Whether any test or operator script outside `src/`, `analysis/`, `scripts/` already computes
  generator lag.
- The headline record's line numbers `evaluate.py:2782` and `:3109` (A2) now correspond to `:3013`
  and `:3340`; the content is the same index-0 selection.
