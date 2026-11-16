# Paper 1 decision record: defects of the analysis chain found by the rehearsal (2026-11-13)

**Status: SIGNED by the researcher in chat on 2026-11-13 ("Ký theo đề xuất"): every proposal of §2
as written, and authorisation to edit `analysis/main/` for these items in the v14 source batch.
Contains no data. No code has been changed by this record.** D-R1, D-R2 and D-R3 change
estimators, how estimates are grouped, or what is reported (Category B, guardrail 5); D-R4 and
D-R5 (a) are Category A unless their spec finds a choice no signed record fixes.

- Origin: the end-to-end rehearsal on simulated data with known parameters
  (`analysis/rehearsal/`, commits `fbc2bd1`, `eb4e2fe` on `feature/paper1-pre-pilot-tools`;
  spec `docs/plans/2026-11-13-paper1-pre-pilot-tools-and-rehearsal-spec.md` §7). An independent
  review (round 2, 2026-11-13) confirmed D-R1 to D-R3 against the code and the real v3 configs.
- Reproducers: `tests/analysis/test_measurement_integrity_reproducers.py::TestRehearsalDefects`
  (`test_dr1_length_model_converges`, `test_dr2_mix1_and_mix2_have_separate_strata`,
  `test_dr3_figure_r2_inputs_in_report`), strict xfail in the allowlisted form (moved there on
  2026-11-13 from `test_rehearsal.py`, because the T12 audit allows strict xfail only in that
  file). Each must XPASS, and lose its marker, in the commit that fixes it.
- Related signed records: Gap 1 / 6B amendment `2026-11-09` (§1.4 item 2), display items
  `2026-11-13` (Table R, Figures R1 and R2), deadline-grid binding `2026-11-13` (option O2,
  planned for the v14 source batch).

## 1. Defects

Marking: **[run]** verified by running; **[read]** inferred from reading code.

### D-R1 Length model fitted without convergence (all predictions that use N)

- **[run]** `analysis/main/length_model.fit_length` uses plain gradient descent from zero weights
  (initial hazard 0.5), `learning_rate = 0.15`, `max_iter = 80`, `l2_penalty = 1e-3`
  (`AnalysisContract` defaults, `length_model.py:52-64`, loop `:222-240`). On TRAIN rows whose
  empirical mean N per mark is 24 / 72 / 111 / 149 tokens, the fit stops unconverged and predicts
  a mean N of 10.1–10.8 tokens at every mark.
- **[run]** Consequence in the tiny rehearsal: online predicted mean S 0.112 s against 0.639 s
  observed (-82 %); the oracle prediction, which uses the realised N, is within 0.7 %. Q0 mean T
  error about -91 %. The oracle-online difference of Figure R2 would then measure an optimiser
  failure, not output-length uncertainty (RQ3 reading rule of the display record).
- **[read]** `converged=False` is serialised into the manifest (`service_model.py:2024-2048`) but
  nothing refuses it.
- **[run]** With `max_iter = 2000` the fit is still unconverged; mean N 24.9 / 66.5 / 95.0 / 120.8
  against a truth of 24.5 / 67.9 / 102.4 / 139.9 (one run, 60 TRAIN rows per mark).
- **[read]** The signed Gap 1 record already names the problem for the `c_adm` TOST (§1.4: "may
  be unconverged ... Convergence must be asserted"), and `analysis/preregistered/length_checks.py`
  refits with `l2_penalty = 0, max_iter = 5000` and refuses an unconverged fit. The same gradient
  descent is used there; whether 5,000 iterations converge on real data was not checked. If they
  do not, the signed TOST returns no result.

### D-R2 MIX1 and MIX2 at the same load are pooled into one stratum

- **[read]** The v3 stratum key is (model, stage, arrival mode, generation mode, rho[, transfer
  mode]) (`evaluate.py:1263-1280`, `stratum_key_dict` `:2088-2097`); there is no workload.
- **[read]** `configs/nvidia-campaign-v3-final.toml`: RHO075 / MIX2-RHO075 and RHO092 /
  MIX2-RHO092 share stage E3, model main7b, POISSON_RHO, NATURAL_EOS and rho.
- **[run]** Rehearsal: three MIX1 and three MIX2 runs at rho 0.40 produced one stratum with six
  runs.
- Consequence: Table R cannot show its two MIX2 rows, and the MIX1 rows at 0.75 and 0.92 mix two
  workloads. The CV(N) comparison and H3 are not affected (they are computed elsewhere, Task 14).

### D-R3 Report v3 lacks the inputs of signed Figure R2

- **[read]** `service_evaluation` carries oracle and online CRPS only (`evaluate.py:1680-1697`).
  There is no B0 CRPS and no queue prediction with the oracle kernel.
- B0 is defined in the design (§8.1: token-linear regression, oracle and online versions at the
  same information boundary). `token_linear` is fitted as a selection candidate
  (`select_service_family`), but only the winning family is frozen and scored on FINAL.

### D-R4 No adapter from collected v3 runs to the analysis inputs (found while writing this record)

- **[read]** The models and `evaluate_final` read rows with `service_s`, `output_tokens`,
  `output_max_tokens`, `c_adm`, `q_adm`, `input_tokens`, `task_class`, `split`, `run_id`, and
  FINAL bundles with `records`, `planned_schedule`, `schedule_sha256`, `Deadlines`,
  `drain_evidence` (`evaluate.py:1286-1300`, `build_queue_scenario` `:322-`). The v3 runner writes
  `raw/<run>/bundle.json` with `outcome.request_rows` holding `S_ms`, `C_adm`, `Q_adm`,
  `output_tokens_actual` (`nvidia_runtime.request_row_to_dict`, `:4283-4307`); prompt ids and
  splits are joined from the measurement inventory.
- **[read]** A search of `src/paper1`, `analysis`, `scripts`, `environment` and `experiments`
  found no code that builds either format from v3 output, and none that writes the
  `sealed-final/{e3,e4,e5}-final.json` files that `OPERATOR_HANDOFF.md:574` tells the operator to
  pass to `evaluate_final_from_files`. Only the rehearsal builds them, from simulation.
- Consequence: after DEVELOPMENT nothing can be fitted, and after FINAL nothing can be evaluated,
  until this exists. The read-only loader `analysis/preregistered/campaign_rows.py` (commit
  `520e0e5`) covers the join from bundles and inventory; it does not yet produce these formats.

### D-R5 Online CRPS cost (engineering, no estimator change)

- **[run]** One family, 10 rows per mark: about 0.02 s per row at M = 32, 0.27 at 128, 1.1 at 256,
  4.5 at 512 (adaptive Simpson over up to M + 1 mixture components; `select_service_family` and the
  FINAL loop `evaluate.py:1300-1337`). The FINAL loop also rebuilds the mixture components for
  each observation (`score_service_observation`, `service_model.py:1560-1590`), while selection
  caches them.
- Not measured: the total for real DEVELOPMENT selection and FINAL evaluation. With tens of
  thousands of observations it is likely hours to days. Real `S_ms` values do not repeat, so the
  existing per-value cache gives little.

## 2. Options and proposal

| Id | Options | Proposal | Category |
|---|---|---|---|
| D-R1 | (a) raise `max_iter` only; (b) Newton–Raphson / IRLS for the penalised logistic hazard with a stated tolerance, start from the empirical log-odds, **and** refuse an unconverged length model at freeze and in the TOST; (c) warm-start the intercept and keep gradient descent | **(b)**. Keep `l2_penalty = 1e-3` for the predictive model and report it as such (Gap 1 §1.4 allows a stated λ); the TOST keeps λ = 0. Same solver in both. | B (estimator) |
| D-R2 | (a) add `workload_id` to the stratum key and `stratum_key_dict`, required for E3/E4 open-loop bundles (refuse a bundle without it); (b) give MIX2 cells a different nominal rho or stage | **(a)**. Option (b) changes campaign configs and cells. Check `_match_declared_region_spec` and the RQ row builders (`_build_v3_rq_rows`, `evaluate.py:3096-3538`) for the new key. | B (grouping of estimates) |
| D-R3 | (a) freeze B0 (`token_linear`) beside the winner, score its oracle and online CRPS on FINAL, and add a Q1-serial prediction with the oracle kernel; (b) amend the display record: Figure R2 panel (a) without B0, panel (b) dropped | **(a)** if the researcher wants Figure R2 as signed; it adds reported quantities, so the display record §5 sentence "does not add ... any reported quantity" is amended by this record. | B (adds reported quantities) |
| D-R4 | (a) write the adapter now (offline, against synthetic v3 bundles), spec under `docs/plans/` first; (b) write it after the pilot | **(a)**. Its choices are already fixed by signed records (Gap 1 support and censoring, Gap 6B, Gap 8B drain evidence, ms to s, splits); any choice they do not fix is listed in the spec for sign-off. | A (new code; no estimator change) unless the spec finds an unfixed choice |
| D-R5 | (a) cache mixture components per (x, z, M) in the FINAL loop and measure the real-size runtime on synthetic data; (b) a faster CRPS for lognormal mixtures (changes numbers within tolerance) | **(a)** now, as a bit-identical change, with a test that the report is byte-identical before and after. (b) only if (a) is not enough, under its own record. | A for (a); B for (b) |

## 3. Consequences

1. `analysis/main/length_model.py`, `service_model.py` and `evaluate.py` are pinned in
   `environment/nvidia/release.json` (`file_digests`, lines 26, 27, 30). Any fix changes
   `build_code_sha256` and needs the `scripts/sync_release_hashes.py` cascade. Proposal: put all
   accepted fixes into the v14 source batch together with the signed deadline-grid binding (O2),
   so that one new release follows. v13 and v12 are not modified (guardrail 3).
2. Timing: the pilot does not use the evaluator (it feeds the MIX2 and Task 12b tools), so none
   of this blocks the pilot run itself. D-R1 and D-R4 block fitting on DEVELOPMENT; D-R2, D-R3 and
   D-R4 block FINAL evaluation; D-R5 may block both in practice.
3. If D-R1 is fixed, the H/Q verdicts of every earlier synthetic test that relied on the
   80-iteration fit may change; those tests are rerun, and a changed expectation is justified in
   the implementing commit, never edited to pass (guardrail 6).

## 4. Not verified

- Real-data behaviour of the length fit and of the TOST refit (no real TRAIN data exist).
- Whether other code paths build analysis rows from v3 output under names not searched
  (`"service_s"`, `planned_schedule`, `"records"`, `request_rows`).
- The runtime projection of D-R5.

## Sign-off

| Item | Decision | Researcher / date |
|---|---|---|
| D-R1 option | ☑ (b) as proposed | Researcher (Thanh), chat 2026-11-13, "Ký theo đề xuất" |
| D-R2 option | ☑ (a) as proposed | same |
| D-R3 option | ☑ (a) as proposed; display record §5 sentence amended by this record | same |
| D-R4: write the adapter spec now | ☑ yes | same |
| D-R5 (a): bit-identical caching and runtime measurement | ☑ yes | same |
| Authorisation to edit `analysis/main/` for the accepted items, in the v14 source batch | ☑ | same |

## Addendum (2026-11-13, implementation of D-R3)

Freezing B0 beside the winner required one change outside `analysis/main/`:
`src/paper1/nvidia_evidence.verify_final_model_freeze_bundle` (used at FINAL initialisation)
accepted only the exact manifest key set and would have refused a bundle with
`baseline_service_model`. The researcher authorised this `src/paper1/` edit in chat on
2026-11-13 ("Cho phép sửa"). The verifier now accepts `baseline_service_model` as the only
optional key and requires it to be a `token_linear` model; the payload hash already covered it.
Tests: `tests/analysis/test_dr3_baseline.py::test_dr3_final_init_verifier_*`.
