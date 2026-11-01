# Decision: Paper 1 methodology revisions before GPU collection (2026-11-01)

- **Status:** ACCEPTED (offline implementation and tests complete; GPU qualification still pending)
- **Scope:** `research/paper1-stochastic-service-queueing`
- **Trigger:** external methodological design review of commit `4b9827d` (verdict *Approve with required methodological revisions*), independently re-verified against source.
- **Authoritative design:** `configs/nvidia-campaign-v2-main.toml` (`FULL_STUDY`, SHA-256 `b5f35cd14a9cc8f69865b2a5c14ce216015a3cdf522d3948670dcc410af490af`) plus derived phase manifests `nvidia-campaign-v2-{pilot,dev,final}.toml`. `nvidia-campaign-v1` (132 runs, `8c19724fdb20…`) is historical / audit-only.

## Verified findings (pre-revision)

| ID | Finding | Evidence (pre-revision source) |
|---|---|---|
| F1 | CAP-CAL R0 and Poisson probes used `FIXED_LENGTH` (`ignore_eos=True`) while every open-loop cell (OPEN-DEV, E3, E4, E5) uses `NATURAL_EOS`; `rho_nom = lambda / lambda_cap_hat` therefore normalised by the capacity of a different workload. | `_LiveCapProbe` in `src/paper1/nvidia_commands.py` |
| F2 | R0 issued requests sequentially (peak concurrency 1) instead of the runbook's closed-loop C16; with `max_num_seqs = 16` the ladder `<= 2 x R0` essentially cannot bracket capacity, so CAP-CAL would end `CAPACITY_UNRESOLVED` on the GPU. | `measure_closed_loop_r0` |
| F3 | Poisson probes ran on a blocking `ThreadPoolExecutor(max(32, ceil(2*lambda)))`: near capacity the client, not the server, saturates and the dispatch-lag gate fails, biasing `lambda_cap_hat` low (semi-closed loop, contrary to runbook section 7). | `run_poisson_probe` |
| F4 | CAP-CAL prompts were selected by keys that never match prepared bundle keys (run IDs), so the pool silently fell back to the lexicographically first bundle — on `release-assets-v1` an `external3b` E5 measurement inventory (FINAL split) used for **both** models. | `_select_prompt_item` |
| F5 | Production `runtime-config.json` carries no `request_timeout_s`; calibration fell back to a 15 s timeout / `deadline_ms=15000` instead of the 300 s campaign limit. | `prepare-operator-inputs.py`, probe constructors |
| F6 | DEADLINE-CAL dispatched all 1 100 requests at once through a 64-worker pool (a closed loop near saturation, not Poisson at `rho = 0.40`), in `FIXED_LENGTH`, so the deadline grid was computed in the wrong regime. | `_build_production_estimate_probes._dl_probe` |
| F7 | `fit_service` / `fit_length` rejected only `FINAL`; `SELECTION` rows and unlabelled rows (defaulted to `TRAIN`) were accepted. | `analysis/main/service_model.py`, `length_model.py` |
| F8 | Gamma/Weibull were not fitted: all families shared log-OLS weights and residual sigma; Gamma `k = 1/sigma^2` and Weibull `k = 1/sigma` with a lognormal mean. For Weibull this inflates log-scale dispersion by `pi/sqrt(6) ~ 1.28`, biasing the family comparison toward Lognormal by construction. | `fit_service`, `service_distribution_spec` |
| F9 | `RQ4b` (calibrated 3B transfer) needs a 3B DEVELOPMENT split, but `v2-dev` has no `external3b` cells. | campaign configs, `evaluate.py` |
| F10 | Manuscript still described the v1 132-run plan. | `manuscript/paper1_ru.tex` |

## Decisions

- **D1 — CAP-CAL workload identity.** `select_cap_cal_prompt_pool` (`nvidia_calibration.py`) resolves, fail-closed: explicit `cap_cal[:<model>]` bundle, else the first TRAIN (then SELECTION) bundle of the same model whose generation mode is `NATURAL_EOS` and whose prompts satisfy the full 4-mark MIX1 composition (`((64,32), (256,128), (1024,256), (4096,512))` all present, no outside marks) and uniform 4-mark balance rule (`UNIFORM_4_MARK_MIX1`) and one non-FINAL split label; a different model's bundle is allowed only if the asset `tokenizer-input-receipt.json` proves identical tokenizer inputs and chat template (true for Qwen2.5-7B/3B). A workload fingerprint (source, split, `distribution_rule`, mark counts, mark proportions, `prompt_pool_sha256`) is written to `qualification/capacity-workload-<model>.json` and `estimate_summary.capacity_workloads`.
- **D2 — R0.** Genuine closed loop of 16 clients (`max_num_seqs`), 30 s warm-up, completions counted in a 120 s window (`measure_closed_loop_throughput`); evidence includes `peak_in_flight`.
- **D3 — Poisson probe dispatch.** `dispatch_scheduled_requests` keeps arrivals open-loop with a pool sized to `[limits].outstanding_cap` (512); reaching the cap stops dispatch, sets `SAFETY_CAP_REACHED`, and records unsent requests (`unsent_generator_cap`). Send offsets (`raw_wall_offsets_s`, `actual_send_offsets_s`) are recorded on the worker thread right before `run_one` executes on the shared `perf_counter` clock anchored at `t0`, while pre-`pool.submit` offsets are retained separately in `submit_wall_offsets_s`.
- **D4 — Timeouts.** Calibration timeouts come from `[limits].request_timeout_s` (injected into the estimate runtime config; default 300 s); `deadline_ms` equals the timeout.
- **D5 — DEADLINE-CAL.** Poisson arrivals at `0.40 x lambda_cap_hat` (seed 101, 1 100 attempts), same MIX1 / `NATURAL_EOS` pool; requires the resolved capacity (`_LiveDeadlineProbe.set_lambda_cap`). `engine_total_ms` is populated strictly from validated API engine phase durations (`api_queue_ms + api_ttft_after_schedule_ms + api_decode_ms`); missing engine telemetry marks the row `status="missing_engine_telemetry"` (`engine_total_ms=None`, client wall-clock stored separately in `client_e2e_ms`) and fails closed in `run_deadline_calibration`.
- **D6 — Interpretation of `rho_nom`.** A nominal operating-point label relative to the operational `lambda_cap_hat` (bracket stored), distinct from `rho_MG1 = lambda E[S0]` and never reported as GPU utilisation.
- **D7 — Split isolation.** `require_split`: fitting APIs accept only explicit `TRAIN`, selection APIs only explicit `SELECTION`; `FINAL` raises `FinalSplitLeakageError`, anything else (including missing labels) `SplitIsolationError`, which `select_service_family` re-raises instead of recording as a candidate failure. `select_s0_training_rows` ignores unlabelled rows; `verify --measurement-only` rejects ledger runs without a split.
- **D8 — Family-specific estimation.** Same criterion for every parametric family (penalised maximum likelihood on TRAIN, same covariates and L2 structure, mode-specific location weights, shared dispersion): Lognormal (penalised LS on `log S`, pooled-RMS sigma), Gamma GLM with log link (penalised IRLS; shape from `log k - digamma(k) = mean(y/mu - 1 - log(y/mu))`; stored dispersion = CV `1/sqrt(k)`; `exp(eta)` = mean), Weibull AFT (block-coordinate Newton / monotone root for `b`; stored dispersion = `b = 1/k`; `exp(eta)` = scale). Selection by CRPS on SELECTION is unchanged.
- **D9 — RQ4b deferred.** Paper 1 claims only `RQ4a` (zero-shot transfer of the frozen `main7b` manifest). `RQ4b` stays `PENDING_CALIBRATED_3B_EVIDENCE`; E5 FINAL is never used for fitting. Reinstatement requires adding `external3b` DEVELOPMENT cells before FINAL.
- **D10 — Single authoritative campaign.** Manuscript, runbook and handoff now cite the v2 contract (186 runs; 54 TRAIN / 81 SELECTION / 51 FINAL; 492 000 target completions / 541 200 attempts); v1 is labelled historical.

## Review round 1 (independent reviewer) — resolved

- **P1-a:** `run_deadline_calibration` now rejects `PilotRunEvidence` with `safety_cap_reached=True`; `_LiveDeadlineProbe` refuses `deadline_cal_time_scale != 1` unless `allow_compressed_calibration_time` is explicitly set (offline fixtures only).
- **P1-b:** dispersion bounds are family-neutral on the log-scale standard deviation `[0.05, 2.0]` (Weibull `b` bounds rescaled by `sqrt(6)/pi`), both at fit time and in `service_distribution_spec`.
- **P2:** gamma IRLS step-halving and convergence use the penalised deviance; only `r0_max_requests` may truncate R0 (legacy sequential keys ignored, `truncated_by_max_requests` recorded); explicit `cap_cal` bundles must carry MIX1 marks and no FINAL bundle/prompt split; candidate bundles require per-prompt `NATURAL_EOS`; the tokenizer receipt is confined to the campaign directory.
- **Accepted (documented, not changed):** penalty strength in log-likelihood units differs slightly by family (negligible at `l2 = 1e-3`); serialized `ServiceModel` payloads carry no estimator-version field — no gamma/Weibull manifests fitted with the pre-revision mapping exist, and analysis source digests in frozen manifests bind the estimator code.

## Review round 2 (fix regions only) — no P0/P1

- Both P2 notes were addressed: `measure_closed_loop_throughput` reports `truncated_by_max_requests` itself (also when the ceiling is hit during warm-up), and the default `workload/` receipt root goes through the campaign-confined path helper.

## Review round 3 (external follow-up review of `be58fce`) — resolved

- **P1-1 (`DEADLINE-CAL` engine timing isolation):** `_LiveDeadlineProbe` no longer falls back to `e2e_ms` or `(recv_ns - send_ns) / 1e6` when API phase durations are absent; rows without valid engine phase telemetry set `engine_total_ms = None`, `status = "missing_engine_telemetry"`, keep `client_e2e_ms` separately, and are rejected by `run_deadline_calibration`.
- **P1-2 (Dispatch lag measured at actual worker send start):** `dispatch_scheduled_requests` records `raw_wall_offsets_s` and `actual_send_offsets_s` inside the worker immediately before `run_one(spec)` on the shared `t0` clock (`submit_wall_offsets_s` kept separately for diagnostics), so worker startup/scheduling delay is reflected in `dispatch_lag_p99_s`.
- **P1-3 (`MIX1` composition & balance enforcement):** `_validate_mix1_pool_composition` requires all 4 canonical `MIX1` marks and enforces the uniform 4-mark balance rule (`max(c)-min(c) <= 1` for `N < 32`; 4-sigma binomial band around `0.25` for `N >= 32`) on both explicit `cap_cal` and prepared-bundle paths.
- **Transfer bundle packaging:** Repackaged `outputs/releases/2026-10-31-transfer-bundle-v6` and `outputs/releases/2026-11-01-transfer-bundle-v7` with the updated source tree and verified descriptor + asset digests.

## Consequences and remaining work

- Hash-locked artefacts (release descriptor, pinned test/manuscript digests) were re-baselined through `scripts/sync_release_hashes.py` plus the pinned-digest tables in `tests/test_nvidia_remediation_audit.py`.
- Not addressed offline (require GPU): E0 + A/B/C qualification, PILOT_ONLY run, pilot audit (W + S = T, error rates, N distribution, state support, dependence), final sample/precision policy before DEVELOPMENT freeze.
- Documented scope limits (P2): synthetic prompt bank; E1/E2 token grid is not a full factorial design, so separate `L_in` / `M` effects are interpreted only within the sampled combinations.
