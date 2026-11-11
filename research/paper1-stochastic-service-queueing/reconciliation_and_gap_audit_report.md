# Paper 1 — Source-Verified Reconciliation & Measurement Integrity Gap Audit Report

- **Repository**: `quangtuanitmo18/PhD-Research`
- **Project Root**: `research/paper1-stochastic-service-queueing/`
- **Verified Baseline Commit (`main`)**: `12a273c2e86ab865ef0ed695c2c95c43e8200194`
- **Draft PR #2 Branch (`audit/paper1-v2-dataset-part-a`)**: `2aee05c19c3ea388d8e2c775cf32feb5a8370203` (Python 3.12 compatibility patch only; kept strictly separate from this audit report)
- **Verification Method**: Every file path, Git blob SHA, byte count, line count, AST function/class definition, code excerpt, call path, and minimal reproducer in this document was extracted and executed directly against commit `12a273c2e86ab865ef0ed695c2c95c43e8200194` via `git ls-tree -r -l`, `git show 12a273c2e86ab865ef0ed695c2c95c43e8200194:<exact_path>`, Python `ast.parse`, and `research/paper1-stochastic-service-queueing/.venv/bin/python`.

---

## 1. Exact Git Blob Inventory & AST Function Map at `12a273c2e86ab865ef0ed695c2c95c43e8200194`

All paths below are relative to repository root (`research/paper1-stochastic-service-queueing/...`). Line counts are reported both as newline-terminated lines (`len(src.splitlines())` / `wc -l`) and GitHub web UI lines (`splitlines() + 1` when the file ends with a trailing `\n`).

### 1.1 `analysis/main/` Modules

| Exact Repository Path | Git Blob SHA (`12a273c`) | Bytes | Lines (`\n` / GitHub UI) | Key Top-Level AST Classes & Functions (`start–end`) |
| :--- | :--- | ---: | ---: | :--- |
| `research/paper1-stochastic-service-queueing/analysis/main/__init__.py` | `7b35ca4980fd4e631e4e829bf05bd2bcacb18198` | 73 | 1 / 2 | *(module docstring only)* |
| `research/paper1-stochastic-service-queueing/analysis/main/length_model.py` | `c6975a8a4b4ee621326d9770c187d04e4c560997` | 9,029 | 271 / 272 | `FinalSplitLeakageError` (`11–12`), `SplitIsolationError` (`15–20`), `require_split` (`23–37`), `normalize_task_class` (`47–48`), `AnalysisContract` (`52–64`), `LengthModel` (`68–75`), `mixture_cdf` (`78–116`), `_sigmoid` (`119–124`), `_raw_hazard_features` (`127–144`), `fit_length` (`147–233`), `pmf` (`236–271`) |
| `research/paper1-stochastic-service-queueing/analysis/main/service_model.py` | `1db794c2edc1383ede9bf6c3e4e06ba47873a0ad` | 148,070 | 3,549 / 3,550 | `ServiceModel` (`105–113`), `ServiceMoments` (`116–145`), `S0Policy` (`149–230`), `S0Eligibility` (`234–262`), `S0FitResult` (`266–288`), `QueuePolicy` (`292–495`), `_feature_vector` (`691–712`), `_solve_linear_system` (`715–731`), `fit_service` (`734–785`), `_design_matrix` (`806–827`), `_predict_log_location_median` (`1096–1117`), `validate_output_token_count` (`1126–1133`), `service_distribution_spec` (`1136–1184`), `online_service_moments` (`1310–1321`), `sample_online_service` (`1456–1488`), `online_mixture_components` (`1491–1516`), `oracle_cdf` (`1519–1531`), `online_cdf` (`1534–1551`), `select_service_family` (`1678–1787`), `select_s0_training_rows` (`2286–2403`), `fit_s0` (`2418–2483`), `s0_identity_payload` (`2486–2545`), `_validate_t9_s0_identity_payload` (`2548–2722`), `is_s0_mark_supported` (`2732–2748`), `_validate_freeze_context` (`2794–3045`), `freeze_models` (`3172–3238`) |
| `research/paper1-stochastic-service-queueing/analysis/main/queue_models.py` | `bddb41035ed13330816d130ef262a754ba5b7aa0` | 30,608 | 847 / 848 | `StateSimulationContract` (`28–32`), `PlannedAttempt` (`36–45`), `QueueScenario` (`49–61`), `Q0Result` (`65–111`), `QueuePrediction` (`115–162`), `Simulation` (`166–173`), `mg1_mean` (`206–223`), `q0_mg1` (`226–318`), `simulate_serial` (`321–373`), `simulate_state` (`376–465`), `_prepare_scenario_attempts` (`468–484`), `simulate_scenario_serial` (`487–640`), `simulate_scenario_state` (`643–827`) |
| `research/paper1-stochastic-service-queueing/analysis/main/evaluate.py` | `c2cfae1a4e79d06a73bb5feb35fcdfd0ba1e791f` | 323,866 | 7,064 / 7,065 | `build_queue_scenario` (`264–477`), `_RunT10Data` (`599–812`), `_serialize_metric_eval_dict` (`815–826`), `_evaluate_coverage_metric` (`829–937`), `_evaluate_deadline_metric` (`940–1040`), `evaluate_final` (`1043–2886`), `evaluate_final_from_files` (`3452–3495`), `evaluate_selection_adequacy` (`3897–4910`), `verify_selection_adequacy_report` (`5327–5758`) |
| `research/paper1-stochastic-service-queueing/analysis/main/uncertainty.py` | `ef5f8903e0aaab28e3b5cb1818b25b20bb67dfde` | 62,770 | 1,558 / 1,559 | `UncertaintyPolicy` (`142–542`), `RunBlocks` (`546–576`), `IntervalSummary` (`751–786`), `paired_bootstrap` (`800–899`), `classify_interval` (`902–954`), `evaluate_near_zero_or_relative_metric` (`994–1154`), `evaluate_tail_p99_metric` (`1157–1326`), `classify_deadline_with_censoring` (`1329–1367`) |
| `research/paper1-stochastic-service-queueing/analysis/main/probability_scores.py` | `b396162601ff843e7164ba839104106eee35bba1` | 44,491 | 1,080 / 1,081 | `DistributionSpec` (`55–132`), `CrpsPolicy` (`136–205`), `CrpsResult` (`212–222`), `crps_distribution` (`533–617`), `crps_mixture` (`758–924`), `crps_from_cdf` (`927–1080`) |

### 1.2 `src/paper1/` Modules Referenced in Audit

| Exact Repository Path | Git Blob SHA (`12a273c`) | Bytes | Lines (`\n` / GitHub UI) | Key Top-Level AST Classes & Functions (`start–end`) |
| :--- | :--- | ---: | ---: | :--- |
| `research/paper1-stochastic-service-queueing/src/paper1/e0.py` | `05aacecf35494b98bc73f60f2791587cfdeb8e59` | 23,453 | 648 / 649 | `E0Config` (`65–81`), `QualificationReport` (`100–108`), `run_e0` (`124–127`), `_run_e0` (`130–234`), `_vllm_capability` (`291–313`), `_validate_rows` (`316–335`), `_vllm_rows_qualified` (`338–345`), `_verify_bundle` (`443–487`) |
| `research/paper1-stochastic-service-queueing/src/paper1/latency.py` | `8c9d7662e1c882f430d80379d7744771c3a10b42` | 5,573 | 146 / 147 | `_client_timestamp_errors` (`10–28`), `derive_client_metrics` (`31–54`), `derive_deadline_indicators` (`57–87`), `apply_server_metrics` (`90–111`), `validate_request_timing` (`114–146`) |
| `research/paper1-stochastic-service-queueing/src/paper1/telemetry.py` | `df1e4246dee71c245e591bc3ba0de0a045c1e53f` | 8,674 | 226 / 227 | `VllmCapabilityRecord` (`41–90`), `_valid_duration` (`93–102`), `_derived_duration` (`105–108`), `_is_single_sequence` (`111–121`), `_all_core_fields_observed` (`124–125`), `build_vllm_capability_record` (`128–155`), `parse_vllm_metrics` (`158–184`), `qualify_server_timing` (`187–226`) |
| `research/paper1-stochastic-service-queueing/src/paper1/records.py` | `5c95c52945fba56f704ef1cd1c1eb4a1ae78721a` | 8,345 | 222 / 223 | `GenerationMode` (`26–28`), `RequestStatus` (`31–38`), `MetricQualification` (`41–44`), `ServerTiming` (`53–77`), `RunRecord` (`84–144`), `RequestRecord` (`147–189`; `validate_actual_output` at `182–189`), `IterationRecord` (`192–222`) |
| `research/paper1-stochastic-service-queueing/src/paper1/vllm_admission.py` | `6f5fc99028443e888d36b7211552aabdc48b37a3` | 189,592 | 4,710 / 4,711 | `AdmissionEvent` (`218–237`), `RequestRow` (`241–257`), `AdmissionConfig` (`264–279`), `VllmAdmissionCollector` (`768–2354`; `record_schedule_decision` at `2147–2199`, `time.monotonic_ns()` at `2112, 2161, 2252, 2318`), `validate_admission_trace` (`2737–3811`), `join_state` (`3814–3928`) |
| `research/paper1-stochastic-service-queueing/src/paper1/nvidia_runtime.py` | `5eca6b0176d6ebf1347575e05223e48d4235a082` | 349,432 | 7,700 / 7,701 | `build_request_rows_from_observations` (`4054–4194`), `reconcile_admission_events_and_requests` (`4224–4394`), `NvidiaRuntime` (`4397–7697`; `_build_stream_dispatcher` at `6530–6796`, `execute_run` at `6798–7697`) |
| `research/paper1-stochastic-service-queueing/src/paper1/nvidia_qualification.py` | `690e78d91299f5668aed43c2500ef6caac111ead` | 148,400 | 3,650 / 3,651 | `verify_compatibility` (`2244–2317`) |
| `research/paper1-stochastic-service-queueing/src/paper1/nvidia_calibration.py` | `f15979bc12425c233b745288f9e5e4a5a83838e4` | 68,911 | 1,699 / 1,700 | `run_deadline_calibration` (`943–1160`) |
| `research/paper1-stochastic-service-queueing/src/paper1/nvidia_commands.py` | `730acf88e95c8865a53a5d71887412c2f507f733` | 228,789 | 5,441 / 5,442 | `_resolve_explicit_client_clock_domain_id` (`581–586`) |
| `research/paper1-stochastic-service-queueing/src/paper1/backends/openai_stream.py` | `7e7651b14f8e2e63ad2ee94d5628ab45fdef9440` | 25,171 | 595 / 596 | `OpenAIStreamingBackend` (`109–591`; `generate` at `219–360`, `time.perf_counter_ns()` at `222`) |
| `research/paper1-stochastic-service-queueing/src/paper1/engine_overhead_analysis.py` | `145fe21a93bd9a94221feeaa81a3e77669629ec9` | 21,289 | 519 / 520 | `_row_reasons` (`337–379`) |
| `research/paper1-stochastic-service-queueing/src/paper1/nvidia_workload.py` | `7d8ebcd84b9c8decfbdcf80afcd3c94c00e2af23` | 71,436 | 1,643 / 1,644 | `ArrivalMode` (`36–41`), `WorkloadRun` (`77–126`), `_iter_attempt_rows` (`1202–1271`; `request_id` formatting at `1243`), `generate_campaign_artifacts` (`1401–1501`) |

---

## 2. Explicit Reconciliation of Erroneous Citations

Two distinct sets of inaccurate source references appeared in earlier discussions:
1. **Table 2A (Summary Citation Errors Flagged by Independent Review)**: Five fabricated or misattributed file/line/function citations that appeared in the previous conversation summary.
2. **Table 2B (Conceptual Helper Names in Earlier Audit Prompt)**: Five conceptual helper function names (`_is_admissible`, `_is_admissible_service_row`, `_validate_row`, `_filter_admissible`, `_validate_eval_row`) that do not exist as named functions in `12a273c2e86ab865ef0ed695c2c95c43e8200194` because the codebase implements those checks inline inside larger functions.

### 2.1 Table 2A — Reconciliation of the 5 Erroneous Citations Flagged by Independent Review

| Erroneous Citation in Previous Summary | Why It Failed Verification on GitHub (`12a273c`) | Verified Ground Truth at `12a273c2e86ab865ef0ed695c2c95c43e8200194` |
| :--- | :--- | :--- |
| `length_model.py:469–512 — fit_length()` | `analysis/main/length_model.py` (blob `c6975a8a4b4ee621326d9770c187d04e4c560997`) has only **271 lines** (272 in GitHub UI). Lines `469–512` do not exist. | `fit_length(train, contract=None)` is defined in `analysis/main/length_model.py` at **lines `147–233`**. |
| `length_model.py:345–357 — _extract_n()` | `analysis/main/length_model.py` has only 271 lines and contains **no function named `_extract_n()`**. | Output token extraction and clamping in `length_model.py` is performed **inline inside `fit_length()` at lines `163–165`**: `lin = int(row["input_tokens"])`, `cap_m = int(row["output_max_tokens"])`, `obs_n = min(int(row["output_tokens"]), cap_m)`. In `service_model.py`, output-token validation is `validate_output_token_count()` at **lines `1126–1133`** and inline inside `select_s0_training_rows()` at **lines `2341–2362`**. |
| `service_model.py:2449 — fit_service()` | Line `2449` in `analysis/main/service_model.py` (blob `1db794c2edc1383ede9bf6c3e4e06ba47873a0ad`) is inside `fit_s0()`, not `fit_service()`. | `fit_service(train, family, contract=None, *, extra_features=())` is defined in `analysis/main/service_model.py` at **lines `734–785`**. Meanwhile, `fit_s0()` is defined at **lines `2418–2483`** (and calls `fit_service(eligible_rows, base_family, cfg)` at **line `2466`**). |
| `evaluate.py:755–841 — _filter_completed()` | `analysis/main/evaluate.py` (blob `c2cfae1a4e79d06a73bb5feb35fcdfd0ba1e791f`) contains **no function named `_filter_completed()`**. Lines `599–812` are `class _RunT10Data`, `815–826` are `_serialize_metric_eval_dict()`, and `829–937` are `_evaluate_coverage_metric()`. | Completion filtering in `analysis/main/evaluate.py` is performed **inline** inside `evaluate_final()` at **line `1226`** (`if not rec.get("completed", True): continue`) and **line `1381`**, inside `evaluate_selection_adequacy()` at **line `4078`** (`is_comp = bool(r.get("completed", True))`), and inside `verify_selection_adequacy_report()` at **line `5547`**. |
| `analysis/main/e0.py` | Returns HTTP 404 on GitHub because no file named `e0.py` exists under `analysis/main/`. | The E0 qualification module is located at **`research/paper1-stochastic-service-queueing/src/paper1/e0.py`** (blob `05aacecf35494b98bc73f60f2791587cfdeb8e59`, **648 lines**), where `_validate_rows()` is at **lines `316–335`** and `_vllm_rows_qualified()` is at **lines `338–345`**. |

### 2.2 Table 2B — Reconciliation of the 5 Conceptual Helper Names from Earlier Audit Prompt

| Conceptual Name in Earlier Prompt | Exists in `12a273c`? | Verified Ground Truth at `12a273c2e86ab865ef0ed695c2c95c43e8200194` |
| :--- | :---: | :--- |
| `length_model.py: _is_admissible` | No | Inline row loop inside `fit_length()` at `analysis/main/length_model.py:159–173`, plus `pmf()` at `analysis/main/length_model.py:236–271` (`probs = [0.0] * (M + 1)`). |
| `service_model.py: _is_admissible_service_row` | No | `select_s0_training_rows()` at `analysis/main/service_model.py:2286–2403` (specifically row filtering at `2303–2369`), plus `validate_output_token_count()` at `analysis/main/service_model.py:1126–1133`. |
| `service_model.py: _validate_row` | No | Inline checks in `select_s0_training_rows()` (`analysis/main/service_model.py:2341–2362`), `NvidiaRuntime.execute_run()` (`src/paper1/nvidia_runtime.py:7429–7448`), `validate_admission_trace()` (`src/paper1/vllm_admission.py:3702–3708`), and `join_state()` (`src/paper1/vllm_admission.py:3865–3878`). |
| `evaluate.py: _filter_admissible` | No | Inline completion filter loops in `evaluate_final()` (`analysis/main/evaluate.py:1224–1236` and `1373–1403`), `evaluate_selection_adequacy()` (`4077–4085`), and `verify_selection_adequacy_report()` (`5546–5552`). |
| `evaluate.py: _validate_eval_row` | No | Inline timing decomposition and deadline checks across `src/paper1/vllm_admission.py:3163–3184, 3734, 3759–3784`, `src/paper1/latency.py:69, 79, 114–146`, `src/paper1/e0.py:316–345`, `analysis/main/evaluate.py:1525, 1640, 2694, 4118, 5581`, and `analysis/main/uncertainty.py:936`. |

---

## 3. Executive Classification Matrix of Gaps 1–8

Every finding is classified into one (or a precise combination) of four categories required by the review directive:
- **Confirmed Bug**: A concrete defect where valid/expected invocation produces inconsistent state, silent corruption, or contradictory outputs across modules at commit `12a273c`.
- **Single-Validator Limitation (Guarded Upstream/Downstream)**: A function or validator omits a check when called in isolation, but upstream producers or downstream validators enforce the invariant in the normal end-to-end campaign pipeline.
- **Contract Ambiguity**: Two modules implement different mathematical or schema conventions because the specification does not pin down a single canonical rule.
- **Methodological Limitation**: A modeling simplification or statistical design limitation rather than an implementation bug.

| Gap ID | Sub-Issue | Exact File & Line Range (`12a273c`) | Classification | End-to-End Pipeline Exposure |
| :--- | :--- | :--- | :--- | :--- |
| **Gap 1** | **1A**: `pmf()` assigns positive mass $P(N=0) > 0$ at index `0` | `analysis/main/length_model.py:236–271` (`pmf`) | **Contract Ambiguity & Methodological Limitation** | Active in all `NATURAL_EOS` online length-mixture predictions (`online_mixture_components`, `online_cdf`, `sample_online_service`). |
| **Gap 1** | **1B**: `validate_output_token_count()` allows $N=0$ when `cap=False`, whereas runtime completion requires $N \ge 1$ | `analysis/main/service_model.py:1126–1133`, `691–712`, `1456–1516` vs `src/paper1/nvidia_runtime.py:7443–7446` | **Contract Ambiguity** | `online_mixture_components()` evaluates service time at $N=0$ ($\log(1+0)=0$), even though completed requests have $N \ge 1$. |
| **Gap 2** | **2A**: `select_s0_training_rows()` omits `phase == "MEASUREMENT"` check | `analysis/main/service_model.py:2286–2403` (`select_s0_training_rows`) | **Confirmed Bug** | If a mixed-phase row list (`WARMUP` + `MEASUREMENT`) is passed to `select_s0_training_rows()` / `fit_s0()`, warmup rows leak into S0 training. |
| **Gap 2** | **2B**: `select_s0_training_rows()` allows $N=0$ and $N > M$ in `NATURAL_EOS`; `fit_s0()` passes unclamped $N$ to `fit_service()` and clamped $\min(N,M)$ to `fit_length()` | `analysis/main/service_model.py:2341–2362`, `2466–2467` vs `analysis/main/length_model.py:163–165` | **Confirmed Bug & Single-Validator Limitation (Guarded Upstream by `nvidia_runtime.py:7443–7446`)** | Guarded upstream during live `NvidiaRuntime` runs, but unguarded in `select_s0_training_rows()` and `fit_s0()`, causing internal $N$ mismatch between `fit_service` and `fit_length`. |
| **Gap 2** | **2C**: `is_s0_mark_supported()` checks `(gmode, lin, m_cap)` and `task_class`, ignoring realized $N$ range | `analysis/main/service_model.py:2369`, `2732–2748` | **Contract Ambiguity & Methodological Limitation** | By design for admission-time marks $(L_{\text{in}}, M)$, but leaves out-of-range realized $N$ extrapolation unflagged. |
| **Gap 3** | **3A**: `build_request_rows_from_observations()` defaults missing `"finish_reason"` key to `"length"` | `src/paper1/nvidia_runtime.py:4148–4152` vs `6632, 6745, 7484–7492` | **Single-Validator Limitation (Guarded Upstream in `NvidiaRuntime.execute_run`)** | In live runs, `"finish_reason"` key is always populated (`None` or string), so the `"length"` fallback is only reachable if called with synthetic dicts omitting the key. |
| **Gap 3** | **3B**: `finish_reason is not None and finish_reason != "length"` allows `finish_reason=None` when $N = M$ | `src/paper1/nvidia_runtime.py:7430–7442`, `src/paper1/vllm_admission.py:3702–3708, 3865–3878` | **Contract Ambiguity / Single-Validator Limitation** | Partially guarded by `output_tokens_actual == output_tokens_max` and `term_ev.terminal_reason`, but permits `finish_reason=None` if $N=M$ coincided with a missing client stream finish reason. |
| **Gap 3** | **3C**: `fit_length()` infers censoring solely from `obs_n < cap_m` without checking `finish_reason` | `analysis/main/length_model.py:163–173` | **Methodological Limitation** | Cannot distinguish natural EOS at token $M$ (`finish_reason="stop"`, $N=M$) from length-cap truncation at token $M$ (`finish_reason="length"`, $N=M$). |
| **Gap 4** | Downstream `evaluate.py` loops read `rec.get("total_s", w + s)` without re-verifying `abs(t - (w + s)) <= tol` | `analysis/main/evaluate.py:1229–1231, 1397–1399, 4081–4085, 5550–5552` vs `src/paper1/vllm_admission.py:3734, 3759–3784` | **Single-Validator Limitation (Guarded Upstream by Runtime/Telemetry Validators)** | Upstream `vllm_admission.py`, `telemetry.py`, `latency.py`, and `nvidia_calibration.py` enforce $T = W + S$; only direct JSON bundle manipulation or synthetic `evaluate.py` inputs bypass it. |
| **Gap 5** | Cross-clock comparison (`perf_counter_ns` vs `monotonic_ns`) if `same_client_engine_clock_domain=True` | `src/paper1/vllm_admission.py:3160–3184`, `2112, 2161, 2252, 2318` vs `src/paper1/backends/openai_stream.py:222` | **Contract Ambiguity / Single-Validator Limitation (Guarded Upstream by `client_clock_domain_id=None` Default)** | Upstream `nvidia_commands.py:581–586` and `nvidia_runtime.py:4060–4089` default `client_clock_domain_id` to `None` (`same_client_engine_clock_domain=False`), so the check is dormant unless explicitly overridden. |
| **Gap 6** | **6A**: `validate_request_timing()` skips decomposition checks when server sub-metrics are `None` on `QUALIFIED_SERVER` rows | `src/paper1/latency.py:114–146`, `src/paper1/e0.py:316–345` | **Confirmed Bug** | `validate_request_timing()` and `e0._validate_rows()` pass a `QUALIFIED_SERVER` record with `server_queue_ms=None, server_service_ms=None` with `[]` errors. |
| **Gap 6** | **6B**: `parse_vllm_metrics()` coerces negative `mean_itl_ms` to `tpot_ms=None` before `qualify_server_timing()` runs | `src/paper1/telemetry.py:180, 187–226`, `src/paper1/latency.py:92–99` | **Contract Ambiguity (Policy Choice on Corrupted Optional Metric)** | `mean_itl_ms`/`tpot_ms` is optional (`_CORE_FIELDS` has only 3 core fields, and `apply_server_metrics` derives `server_tpot_ms` from `decode_ms / (N - 1)` for $N>1$); requires policy choice between Option 6B-1 (downgrade on explicit corrupted `mean_itl_ms`) and Option 6B-2 (core-only qualification). |
| **Gap 7** | **7A**: Deadline boundary `t_val <= d_v` in `evaluate_final()` / `queue_models.py` / `latency.py` vs `t_val <= d_v + 1e-12` in `evaluate_selection_adequacy()` | `analysis/main/evaluate.py:1525, 1640, 2694` vs `analysis/main/evaluate.py:4118, 5581` | **Confirmed Bug & Contract Ambiguity** | For IEEE-754 sums like `w=0.1, s=0.2, d=0.3` (`w+s = 0.30000000000000004`), `evaluate_final()` records a deadline **miss (`0.0`)** while `evaluate_selection_adequacy()` records a deadline **hit (`1.0`)** on the exact same row. |
| **Gap 7** | **7B**: `classify_interval()` uses strict `lo >= lower_bound and hi <= upper_bound` without `1e-12` tolerance | `analysis/main/uncertainty.py:936` | **Contract Ambiguity** | Boundary float rounding at the $10^{-16}$ level (`0.1 + 0.2 > 0.3`) flips `"PASS"` (`INTERVAL_WITHIN_THRESHOLD`) to `"INCONCLUSIVE"` (`STRADDLES_THRESHOLD`). |
| **Gap 8** | **8A**: `simulate_scenario_state()` places simultaneous warmup and measurement arrivals at `meas_origin_s` and tie-breaks by `str(request_id)`, ordering `"meas-0" < "warmup-0"` | `analysis/main/queue_models.py:712–724` & `401` vs `545–572` | **Confirmed Bug** | For $K=1$ where `Q1-serial` and `Q1-state` must be identical, `simulate_scenario_serial()` gives `mean_wait_s = 5.0` while `simulate_scenario_state()` gives `mean_wait_s = 0.0` on the exact same `QueueScenario` because `"meas-0"` jumps ahead of `"warmup-0"`. |
| **Gap 8** | **8B**: `simulate_scenario_serial()` carries warmup `free_at` across `meas_origin_s` without advancing `meas_origin_s` to warmup completion | `analysis/main/queue_models.py:545–572` | **Contract Ambiguity** (coupled with **Bug 8A**) | Warmup service remaining after `meas_origin_s` directly inflates measurement waiting times; coupled with 8A, `Q1-serial` and `Q1-state` handle the boundary inconsistently. |
| **Gap 8** | **8C**: `build_queue_scenario()` rejects warmup records if present in `bundle["records"]` | `analysis/main/evaluate.py:359–379` | **Single-Validator Limitation / Contract Ambiguity** | `build_queue_scenario()` requires `bundle["records"]` to be pre-filtered to `MEASUREMENT` rows despite `planned_schedule` containing `WARMUP` attempts. |

---

## 4. Detailed Gap-by-Gap Technical Audit (Verified at `12a273c2e86ab865ef0ed695c2c95c43e8200194`)

---

### Gap 1: Discrete Hazard Length Model Support $N \in \{0, \dots, M\}$ vs. Completed Service Contract $N \in \{1, \dots, M\}$

#### 4.1.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **File 1**: `research/paper1-stochastic-service-queueing/analysis/main/length_model.py`
  - **Git Blob SHA**: `c6975a8a4b4ee621326d9770c187d04e4c560997` (271 lines)
  - **Functions & Exact Lines**:
    - `fit_length(train, contract=None)`: **lines `147–233`** (`for step_n in range(limit_step):` at **line `169`**)
    - `pmf(model, x, z, M)`: **lines `236–271`** (`probs = [0.0] * (M + 1)` at **line `252`**, loop `for step_n in range(M):` at **line `254`**)
- **File 2**: `research/paper1-stochastic-service-queueing/analysis/main/service_model.py`
  - **Git Blob SHA**: `1db794c2edc1383ede9bf6c3e4e06ba47873a0ad` (3,549 lines)
  - **Functions & Exact Lines**:
    - `_feature_vector(lin, n_tok, c_adm, q_adm, task_class, task_classes, *, uses_q_adm)`: **lines `691–712`** (`math.log1p(max(0, n_tok))` at **line `705`**)
    - `validate_output_token_count(value, *, cap=False)`: **lines `1126–1133`** (`minimum = 1 if cap else 0` at **line `1128`**)
    - `sample_online_service(service, length, x, z, M, rng)`: **lines `1456–1488`** (`for n_tok, prob in enumerate(dist):` at **line `1481`**, calling `sample_service(service, x, z, n_draw, rng)` at **line `1487`**)
    - `online_mixture_components(model, length_model, x, z, M)`: **lines `1491–1516`** (`for n_tok, prob in enumerate(dist):` at **line `1510`**, calling `service_distribution_spec(model, x, z, n_tok)` at **line `1512`**)
- **File 3**: `research/paper1-stochastic-service-queueing/src/paper1/nvidia_runtime.py`
  - **Git Blob SHA**: `5eca6b0176d6ebf1347575e05223e48d4235a082` (7,700 lines)
  - **Function & Exact Lines**: `NvidiaRuntime.execute_run` (**lines `6798–7697`**, specifically lines `7443–7446`: `elif length_mode_val in {"NATURAL", "NATURAL_EOS"} and (actual_n <= 0 or actual_n > target_m): req_completed = False`)
- **File 4**: `research/paper1-stochastic-service-queueing/src/paper1/engine_overhead_analysis.py`
  - **Git Blob SHA**: `145fe21a93bd9a94221feeaa81a3e77669629ec9` (519 lines)
  - **Function & Exact Lines**: `_row_reasons` (**lines `337–379`**, specifically lines `353–354`)

#### 4.1.2 Exact Source Excerpts (`12a273c`)
From `analysis/main/length_model.py:252–271`:
```python
    probs = [0.0] * (M + 1)
    survival = 1.0
    for step_n in range(M):
        raw = _raw_hazard_features(step_n, lin, M, c_adm, task_class, model.task_classes)
        normed = [
            1.0,
            *[
                (raw[j] - model.feature_means[j]) / model.feature_stds[j]
                for j in range(len(raw))
            ],
        ]
        logit = sum(w * f for w, f in zip(model.weights, normed, strict=True))
        hazard = _sigmoid(logit)
        probs[step_n] = survival * hazard
        survival *= 1.0 - hazard
    probs[M] = max(0.0, survival)
    total = sum(probs)
    if total > 0.0:
        probs = [p / total for p in probs]
    return probs
```
From `analysis/main/service_model.py:1126–1133`:
```python
def validate_output_token_count(value: object, *, cap: bool = False) -> int:
    """Validate a discrete count without coercing floats, strings or booleans."""
    minimum = 1 if cap else 0
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        label = "cap M" if cap else "output token count N"
        domain = "positive" if cap else "non-negative"
        raise ValueError(f"{label} must be a {domain} integer, got {value!r}")
    return value
```

#### 4.1.3 End-to-End Call Path & Classification
- **Call Path**:
  1. Upstream runtime (`src/paper1/nvidia_runtime.py:7443–7446`) enforces `actual_n > 0 and actual_n <= target_m` on all completed measurement rows. Thus every valid empirical training row has $N \ge 1$.
  2. During `fit_length()` (`analysis/main/length_model.py:168–173`), `step_n = 0` is included in `for step_n in range(limit_step):`. Even when all training rows have `obs_n >= 1` (`hazard_y = 0.0` at `step_n == 0`), L2-regularized gradient descent (`cfg.l2_penalty = 1e-3`, `cfg.max_iter = 80` at lines `54–55, 205–223`) produces a finite negative logit at `step_n = 0`, so $h_0 = \sigma(\text{logit}_0) > 0$.
  3. Consequently, `pmf()` (`length_model.py:252–271`) always returns a list of length $M+1$ (`indices 0..M`) with `probs[0] > 0.0` in `NATURAL_EOS` mode.
  4. Downstream, `online_mixture_components()` (`service_model.py:1491–1516`) and `sample_online_service()` (`service_model.py:1456–1488`) iterate over `n_tok = 0..M`. For `n_tok = 0`, `service_distribution_spec()` calls `validate_output_token_count(0)` (`cap=False`, so `minimum = 0` succeeds) and evaluates `_feature_vector(..., n_tok=0)` where `math.log1p(max(0, 0)) = 0.0`, assigning positive probability mass `probs[0]` to a 0-token service-time component.
- **Classification**: **Contract Ambiguity & Methodological Limitation** (does not raise an exception because `validate_output_token_count` explicitly allows `N = 0` when `cap=False`, but creates a support mismatch between the runtime completion contract $N \in \{1, \dots, M\}$ and the length-mixture model support $N \in \{0, \dots, M\}$).

#### 4.1.4 Minimal Reproducer (`12a273c`)
- **Input**:
  ```python
  from analysis.main.length_model import fit_length, pmf
  from analysis.main.service_model import fit_service, online_mixture_components

  train_g1 = [
      {"split": "TRAIN", "generation_mode": "NATURAL_EOS", "input_tokens": 128,
       "output_tokens": 4, "output_max_tokens": 8, "c_adm": 1, "q_adm": 0,
       "task_class": "SYNTHETIC_RETRIEVAL", "service_s": 0.04 + 0.001 * i}
      for i in range(10)
  ]
  lm = fit_length(train_g1)
  x = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "NATURAL_EOS"}
  z = {"c_adm": 1, "q_adm": 0}
  p = pmf(lm, x, z, 8)
  sm = fit_service(train_g1, family="lognormal")
  specs, probs = online_mixture_components(sm, lm, x, z, 8)
  ```
- **Observed Output at `12a273c`**:
  - `len(p) == 9` (indices `0..8`)
  - `p[0] == 0.027391153622097743 > 0.0` (2.74% probability mass assigned to $N=0$ despite every training record having $N=4 \ge 1$)
  - `probs[0] == 0.027391153622097743`, evaluating `specs[0]` at $N=0$ (`DistributionSpec(kind='lognormal', parameters=(-3.114348840425799, 0.06473196629076165))`).
- **Expected Scientific Contract**: As detailed in **Decision Record 7.1**, completed requests have support $P(N = n \mid X, Z, M)$ on $n \in \{1, \dots, M\}$ (any 0-token runtime attempt is non-completed `completed = False`), and `pmf()` must not be mechanically renormalized post-hoc without restricting `fit_length()`'s hazard likelihood steps to $n \ge 1$ and resolving EOS (`finish_reason == "stop"`) vs. cap censoring (`finish_reason == "length"`) at $N = M$.

---

### Gap 2: `select_s0_training_rows()` Missing Phase Filter, Asymmetric $N$ Bounds in `NATURAL_EOS`, and `fit_s0()` Internal $N$ Mismatch

#### 4.2.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **File**: `research/paper1-stochastic-service-queueing/analysis/main/service_model.py`
  - **Git Blob SHA**: `1db794c2edc1383ede9bf6c3e4e06ba47873a0ad` (3,549 lines)
  - **Functions & Exact Lines**:
    - `select_s0_training_rows(rows, *, policy=_DEFAULT_S0_POLICY)`: **lines `2286–2403`**
      - `FINAL` split guard: **lines `2294–2296`**
      - Row admissibility loop (`split == "TRAIN"`, `completed is True`, `state_qualified is True`, `arrival_mode`, `c_adm == 1`, `q_adm == 0`, `lin_raw`, `m_raw`, `n_raw`, `s_raw`, `gmode`): **lines `2303–2369`**
      - Support set construction (`support_set.add((gmode, int(lin_raw), int(m_raw)))`): **line `2369`**
    - `fit_s0(eligibility_or_rows, *, winning_family, contract=None, length_model=None, policy=_DEFAULT_S0_POLICY)`: **lines `2418–2483`**
      - Call to `fit_service(eligible_rows, base_family, cfg)` (defined at **lines `734–785`**): **line `2466`**
      - Call to `fit_length(eligible_rows, cfg)` (defined in `length_model.py` at **lines `147–233`**): **line `2467`**
    - `is_s0_mark_supported(s0_identity, *, generation_mode, input_tokens, output_max_tokens, task_class=None)`: **lines `2732–2748`**
- **Upstream Comparison Files**:
  - `research/paper1-stochastic-service-queueing/src/paper1/nvidia_runtime.py`: `NvidiaRuntime.execute_run` (**lines `6798–7697`**, specifically lines `7443–7446`)
  - `research/paper1-stochastic-service-queueing/src/paper1/records.py`: `RequestRecord.validate_actual_output` at **lines `182–189`** (`@model_validator` decorator at line `181`)

#### 4.2.2 Exact Source Excerpts (`12a273c`)
From `analysis/main/service_model.py:2303–2370`:
```python
    for row in rows:
        if row.get("split") != "TRAIN":
            continue  # unlabelled rows are never treated as TRAIN
        if row.get("completed") is not True:
            continue
        if row.get("state_qualified") is not True:
            continue
...
        lin_raw = row.get("input_tokens")
        m_raw = row.get("output_max_tokens")
        n_raw = row.get("output_tokens")
        s_raw = row.get("service_s")
        if (
            isinstance(lin_raw, bool)
            or not isinstance(lin_raw, int)
            or lin_raw < 1
            or isinstance(m_raw, bool)
            or not isinstance(m_raw, int)
            or m_raw < 1
            or isinstance(n_raw, bool)
            or not isinstance(n_raw, int)
            or n_raw < 0
            or isinstance(s_raw, bool)
            or not isinstance(s_raw, (int, float))
            or not math.isfinite(float(s_raw))
            or float(s_raw) <= 0.0
        ):
            continue
        if gmode == "FIXED_LENGTH" and int(n_raw) != int(m_raw):
            continue

        clean_row = dict(row)
        clean_row["service_s"] = float(s_raw)
        eligible_rows.append(clean_row)
        counts_by_mode[gmode] += 1
        run_ids.add(str(row.get("run_id", "default")))
        support_set.add((gmode, int(lin_raw), int(m_raw)))
```
From `analysis/main/service_model.py:2466–2467` (inside `fit_s0`):
```python
    s0_service = fit_service(eligible_rows, base_family, cfg)
    s0_length = length_model if length_model is not None else fit_length(eligible_rows, cfg)
```

#### 4.2.3 End-to-End Call Path & Classification
- **Sub-Issue 2A (Missing `phase` check in `select_s0_training_rows`)**:
  - **Call Path**: `select_s0_training_rows()` (`service_model.py:2303–2369`) checks `split == "TRAIN"`, `completed is True`, `state_qualified is True`, `arrival_mode == "SEQUENTIAL"`, `c_adm == 1`, and `q_adm == 0`, but **never checks `row.get("phase")`**. Any `WARMUP` row in the input sequence is admitted into `eligible_rows` and fitted by `fit_s0()`.
  - **Classification**: **Confirmed Bug**.
- **Sub-Issue 2B ($N=0$ and $N > M$ admitted in `NATURAL_EOS`, causing internal mismatch inside `fit_s0`)**:
  - **Call Path**: Upstream in live execution, `NvidiaRuntime.execute_run()` (`src/paper1/nvidia_runtime.py:7443–7446`) enforces `1 <= actual_n <= target_m`, and `RequestRecord.validate_actual_output()` (`src/paper1/records.py:182–189`) enforces `output_tokens_actual <= output_tokens_max`. However, `select_s0_training_rows()` (`service_model.py:2352–2362`) only checks `n_raw < 0` and `if gmode == "FIXED_LENGTH" and int(n_raw) != int(m_raw): continue`. For `NATURAL_EOS`, it admits both `n_raw == 0` and `n_raw > m_raw`. Worse, when `fit_s0()` (`lines 2466–2467`) runs on `eligible_rows` containing a `NATURAL_EOS` row with `output_tokens = 100 > output_max_tokens = 32`, `fit_service()` (`line 2466`) fits the service regression on unclamped `output_tokens = 100` (`_feature_vector` line `705`), whereas `fit_length()` (`line 2467` $\to$ `length_model.py:165`) silently clamps `obs_n = min(int(row["output_tokens"]), cap_m) = 32`!
  - **Classification**: **Confirmed Bug & Single-Validator Limitation (Guarded Upstream by `nvidia_runtime.py:7443–7446` and `records.py:182–189`)**.
- **Sub-Issue 2C (Mark support ignores realized $N$)**:
  - **Call Path**: `select_s0_training_rows()` (`line 2369`) records `support_set.add((gmode, int(lin_raw), int(m_raw)))`, and `is_s0_mark_supported()` (`lines 2732–2748`) checks `(gmode, lin, m_cap)` and `task_class`.
  - **Classification**: **Contract Ambiguity & Methodological Limitation**.

#### 4.2.4 Minimal Reproducer (`12a273c`)
- **Input**:
  ```python
  from analysis.main.service_model import S0Policy, select_s0_training_rows, fit_s0

  rows_g2 = [
      {"run_id": "r1", "request_id": "warm-1", "split": "TRAIN", "phase": "WARMUP",
       "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1",
       "c_adm": 1, "q_adm": 0, "generation_mode": "FIXED_LENGTH", "input_tokens": 64,
       "output_max_tokens": 16, "output_tokens": 16, "service_s": 0.5, "task_class": "SYNTHETIC_RETRIEVAL"},
      {"run_id": "r1", "request_id": "meas-over-cap", "split": "TRAIN", "phase": "MEASUREMENT",
       "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1",
       "c_adm": 1, "q_adm": 0, "generation_mode": "NATURAL_EOS", "input_tokens": 64,
       "output_max_tokens": 32, "output_tokens": 100, "service_s": 1.2, "task_class": "SYNTHETIC_RETRIEVAL"},
      {"run_id": "r1", "request_id": "meas-zero", "split": "TRAIN", "phase": "MEASUREMENT",
       "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1",
       "c_adm": 1, "q_adm": 0, "generation_mode": "NATURAL_EOS", "input_tokens": 64,
       "output_max_tokens": 32, "output_tokens": 0, "service_s": 0.2, "task_class": "SYNTHETIC_RETRIEVAL"},
  ]
  pol = S0Policy(min_rows_per_mode=1)
  elig = select_s0_training_rows(rows_g2, policy=pol)
  s0_res = fit_s0(elig, winning_family="lognormal", policy=pol)
  ```
- **Observed Output at `12a273c`**:
  - `elig.status == "ELIGIBLE"` and `len(elig.eligible_rows) == 3` (`WARMUP` row, `N=100 > M=32` row, and `N=0` row are all accepted).
  - `s0_res.status == "FROZEN_S0"`, fitting `s0_res.s0_model` on unclamped `output_tokens=100` while `s0_res.length_model` clamps `obs_n = min(100, 32) = 32`.
- **Expected Scientific Contract**: `select_s0_training_rows()` must require `row.get("phase", "MEASUREMENT") == "MEASUREMENT"` and `1 <= n_raw <= m_raw`.

---

### Gap 3: `FIXED_LENGTH` `finish_reason` Defaults, `finish_reason=None` Handling, and `fit_length()` Censoring Indicator

#### 4.3.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **File 1**: `research/paper1-stochastic-service-queueing/src/paper1/nvidia_runtime.py`
  - **Git Blob SHA**: `5eca6b0176d6ebf1347575e05223e48d4235a082` (7,700 lines)
  - **Functions & Exact Lines**:
    - `build_request_rows_from_observations`: **lines `4054–4194`** (`if "finish_reason" in obs: ... else: finish_reason = "length" if req_status is RequestStatus.COMPLETED else None` at **lines `4148–4152`**)
    - `NvidiaRuntime._build_stream_dispatcher`: **lines `6530–6796`** (`"finish_reason": b_res.finish_reason` at **line `6632`**, `"finish_reason": finish_reason` at **line `6745`**)
    - `NvidiaRuntime.execute_run`: **lines `6798–7697`** (specifically lines `7429–7448` and `7484–7492`)
- **File 2**: `research/paper1-stochastic-service-queueing/src/paper1/vllm_admission.py`
  - **Git Blob SHA**: `6f5fc99028443e888d36b7211552aabdc48b37a3` (4,710 lines)
  - **Functions & Exact Lines**:
    - `validate_admission_trace`: **lines `2737–3811`** (terminal event check at **lines `3692–3700`**, `FIXED_LENGTH` `row.finish_reason is not None and row.finish_reason != "length"` check at **lines `3702–3708`**)
    - `join_state`: **lines `3814–3928`** (`early_stop = row.finish_reason is not None and row.finish_reason != "length"` and `fixed_achieved` check at **lines `3865–3878`**)
- **File 3**: `research/paper1-stochastic-service-queueing/analysis/main/length_model.py`
  - **Git Blob SHA**: `c6975a8a4b4ee621326d9770c187d04e4c560997` (271 lines)
  - **Function & Exact Lines**: `fit_length` (**lines `147–233`**, specifically lines `160–173`)

#### 4.3.2 Exact Source Excerpts (`12a273c`)
From `src/paper1/nvidia_runtime.py:4148–4152`:
```python
        if "finish_reason" in obs:
            finish_reason_raw = obs["finish_reason"]
            finish_reason = str(finish_reason_raw) if finish_reason_raw is not None else None
        else:
            finish_reason = "length" if req_status is RequestStatus.COMPLETED else None
```
From `src/paper1/vllm_admission.py:3865–3878` (`join_state`):
```python
        if row.generation_mode is GenerationMode.FIXED_LENGTH:
            early_stop = (
                row.finish_reason is not None and row.finish_reason != "length"
            )
            fixed_achieved = (
                row.request_status is RequestStatus.COMPLETED
                and row.output_tokens_actual is not None
                and row.output_tokens_actual == row.output_tokens_max
                and not early_stop
            )
            if not fixed_achieved:
                reasons.append("FIXED_LENGTH_SHORTFALL")
            if early_stop:
                reasons.append("FIXED_LENGTH_EARLY_STOP")
```
From `analysis/main/length_model.py:163–173` (`fit_length`):
```python
        lin = int(row["input_tokens"])
        cap_m = int(row["output_max_tokens"])
        obs_n = min(int(row["output_tokens"]), cap_m)
        c_adm = int(row["c_adm"])
        task_class = str(row.get("task_class", cfg.task_classes[0]))
        limit_step = cap_m if obs_n >= cap_m else obs_n + 1
        for step_n in range(limit_step):
            hazard_X.append(
                _raw_hazard_features(step_n, lin, cap_m, c_adm, task_class, cfg.task_classes)
            )
            hazard_y.append(1.0 if (obs_n < cap_m and step_n == obs_n) else 0.0)
```

#### 4.3.3 End-to-End Call Path & Classification
- **Sub-Issue 3A (`build_request_rows_from_observations` lines `4148–4152`)**:
  - **Call Path**: Line `4152` only defaults `finish_reason = "length"` when `"finish_reason" not in obs`. Upstream in `NvidiaRuntime._build_stream_dispatcher` (`lines 6632, 6745`) and `NvidiaRuntime.execute_run` (`lines 7484–7492`), `"finish_reason"` is always populated in `resp` and copied into `obs_entry`. Thus, in live runtime execution, `"finish_reason" in obs` is always `True`.
  - **Classification**: **Single-Validator Limitation (Guarded Upstream in `NvidiaRuntime.execute_run`)**.
- **Sub-Issue 3B (`finish_reason is not None and finish_reason != "length"`)**:
  - **Call Path**: In `nvidia_runtime.py:7430–7436`, `vllm_admission.py:3702–3708`, and `vllm_admission.py:3865–3878`, `finish_reason = None` is not treated as an early-stop error. Upstream/downstream guards still require `output_tokens_actual == output_tokens_max` (`nvidia_runtime.py:7440`, `vllm_admission.py:3872`) and non-empty `term_ev.terminal_reason` (`vllm_admission.py:3692`), but if a `FIXED_LENGTH` row has `output_tokens_actual == output_tokens_max` and `finish_reason = None`, both `validate_admission_trace()` and `join_state()` accept it (`fixed_length_achieved = True`).
  - **Classification**: **Contract Ambiguity / Single-Validator Limitation**.
- **Sub-Issue 3C (`fit_length()` censoring rule at `length_model.py:163–173`)**:
  - **Call Path**: `fit_length()` models hazard steps `0 .. M-1` (`limit_step = cap_m if obs_n >= cap_m else obs_n + 1`) and sets `hazard_y = 1.0 if (obs_n < cap_m and step_n == obs_n) else 0.0` without reading `finish_reason`.
  - **Classification**: **Methodological Limitation**.

#### 4.3.4 Minimal Reproducer (`12a273c`)
- **Input**:
  ```python
  from paper1.vllm_admission import (
      AdmissionConfig, AdmissionEvent, GenerationMode, RequestRow, RequestStatus,
      join_state, validate_admission_trace,
  )

  events = [
      AdmissionEvent("req-1", "eng-1", "QUEUED", None, 1_000_000_000, "dom-1", (), ("eng-1",), (), None, external_request_id="resp-1", native_queued_ns=1_000_000_000, event_seq=0),
      AdmissionEvent("req-1", "eng-1", "FIRST_SCHEDULED", "dec-1", 1_001_000_000, "dom-1", ("eng-1",), (), (), None, external_request_id="resp-1", native_scheduled_ns=1_001_000_000, event_seq=1),
      AdmissionEvent("req-1", "eng-1", "COMPLETED", None, 1_005_000_000, "dom-1", (), (), (), "length", external_request_id="resp-1", native_output_envelope_ns=1_005_000_000, pre_finish_status="RUNNING", event_seq=2),
  ]
  row = RequestRow(
      request_id="req-1", response_id="resp-1", engine_request_id="eng-1",
      generation_mode=GenerationMode.FIXED_LENGTH, output_tokens_max=16, output_tokens_actual=16,
      request_status=RequestStatus.COMPLETED, finish_reason=None,
      api_queue_ms=1.0, api_ttft_after_schedule_ms=1.0, api_decode_ms=3.0,
  )
  val = validate_admission_trace(events, [row], AdmissionConfig(clock_domain_id="dom-1", require_bc_source_identity=False))
  joined = join_state([row], val)
  ```
- **Observed Output at `12a273c`**:
  - `val.valid == True` and `joined[0].fixed_length_achieved == True` despite `row.finish_reason is None`.
- **Expected Scientific Contract**: Require `row.finish_reason == "length"` explicitly for `FIXED_LENGTH` completion qualification.

---

### Gap 4: Upstream vs. Downstream Enforcement of Timing Decomposition $T = W + S$

#### 4.4.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **Upstream Producer / Validator Files**:
  - `research/paper1-stochastic-service-queueing/src/paper1/vllm_admission.py` (blob `6f5fc99028443e888d36b7211552aabdc48b37a3`, 4,710 lines): `validate_admission_trace` (**lines `2737–3811`**, specifically lines `3734` and `3759–3784`: `w_ms = (a_ns - q_ns) / 1_000_000.0`, `s_ms = (fin_ns - a_ns) / 1_000_000.0`, `t_ms = w_ms + s_ms`, plus API parity check `math.isclose`), and `join_state` (**lines `3814–3928`**, specifically lines `3897–3899`)
  - `research/paper1-stochastic-service-queueing/src/paper1/telemetry.py` (blob `df1e4246dee71c245e591bc3ba0de0a045c1e53f`, 226 lines): `parse_vllm_metrics` (**lines `158–184`**, specifically lines `172–173`) and `qualify_server_timing` (**lines `187–226`**, specifically lines `210–223`)
  - `research/paper1-stochastic-service-queueing/src/paper1/latency.py` (blob `8c9d7662e1c882f430d80379d7744771c3a10b42`, 146 lines): `validate_request_timing` (**lines `114–146`**, specifically lines `120–141`)
  - `research/paper1-stochastic-service-queueing/src/paper1/nvidia_calibration.py` (blob `f15979bc12425c233b745288f9e5e4a5a83838e4`, 1,699 lines): `run_deadline_calibration` (**lines `943–1160`**, specifically lines `1025–1031`)
- **Downstream Consumer File**:
  - `research/paper1-stochastic-service-queueing/analysis/main/evaluate.py` (blob `c2cfae1a4e79d06a73bb5feb35fcdfd0ba1e791f`, 7,064 lines):
    - `evaluate_final` (**lines `1043–2886`**): specifically lines `1229–1231` and `1397–1399`
    - `evaluate_selection_adequacy` (**lines `3897–4910`**): specifically lines `4081–4085`
    - `verify_selection_adequacy_report` (**lines `5327–5758`**): specifically lines `5550–5552`

#### 4.4.2 Exact Source Excerpts (`12a273c`)
From `analysis/main/evaluate.py:1229–1231` (inside `evaluate_final`):
```python
            s_obs = float(rec["service_s"])
            w_obs = float(rec["wait_s"])
            t_obs = float(rec.get("total_s", w_obs + s_obs))
```
From `analysis/main/evaluate.py:4081–4085` (inside `evaluate_selection_adequacy`):
```python
                    s_val = _require_strict_float(r.get("service_s"), f"{rid}.service_s")
                    w_val = _require_strict_float(r.get("wait_s", 0.0), f"{rid}.wait_s")
                    t_val = _require_strict_float(
                        r.get("total_s", w_val + s_val), f"{rid}.total_s"
                    )
```

#### 4.4.3 End-to-End Call Path & Classification
- **Call Path**:
  1. Upstream in `vllm_admission.py:3734, 3759–3760`, `T_ms` is constructed as `w_ms + s_ms` from native monotonic timestamps and verified against API durations within `config.parity_tolerance_ms` (`lines 3769–3780`). Similarly, `telemetry.py:210–223` verifies `isclose(total_ms, queue_ms + service_ms, abs_tol=1e-9)`.
  2. Downstream in `analysis/main/evaluate.py` (`lines 1229–1231, 1397–1399, 4081–4085, 5550–5552`), `t_obs` / `t_val` is read via `rec.get("total_s", w_obs + s_obs)` without re-verifying `abs(t_obs - (w_obs + s_obs)) <= tol`.
- **Classification**: **Single-Validator Limitation (Guarded Upstream by Runtime/Telemetry Validators)**. A record produced by the normal runtime pipeline cannot violate $T = W + S$, but `evaluate.py` does not re-check the identity if given manually constructed or corrupted JSON bundles.

#### 4.4.4 Minimal Reproducer (`12a273c`)
- **Input**:
  - Upstream `qualify_server_timing(ServerTiming(queue_ms=100.0, ttft_after_schedule_ms=50.0, decode_ms=150.0, service_ms=200.0, total_ms=9900.0, tpot_ms=10.0, source="vllm.per_request_metrics", qualification=MetricQualification.QUALIFIED_SERVER))`
  - Downstream `evaluate.py:1229–1231` on `rec = {"service_s": 0.2, "wait_s": 0.1, "total_s": 9.9}`.
- **Observed Output at `12a273c`**:
  - Upstream `qualify_server_timing` returns `MetricQualification.UNQUALIFIED_SERVER` (rejecting the mismatch).
  - Downstream `evaluate.py:1229–1231` sets `s_obs=0.2, w_obs=0.1, t_obs=9.9` without raising an error.
- **Expected Scientific Contract**: Add a defensive `abs(t_obs - (w_obs + s_obs)) <= 1e-6` assertion in `evaluate.py` record-ingestion loops.

---

### Gap 5: Clock-Domain Comparison Between Client `perf_counter_ns` and Engine `monotonic_ns`

#### 4.5.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **File 1**: `research/paper1-stochastic-service-queueing/src/paper1/backends/openai_stream.py`
  - **Git Blob SHA**: `7e7651b14f8e2e63ad2ee94d5628ab45fdef9440` (595 lines)
  - **Function & Exact Lines**: `OpenAIStreamingBackend.generate` at **lines `219–360`** (`client_send_ns = time.perf_counter_ns()` at **line `222`**)
- **File 2**: `research/paper1-stochastic-service-queueing/src/paper1/vllm_admission.py`
  - **Git Blob SHA**: `6f5fc99028443e888d36b7211552aabdc48b37a3` (4,710 lines)
  - **Functions & Exact Lines**:
    - `VllmAdmissionCollector.record_schedule_decision`: **lines `2147–2199`** (`post_ns = time.monotonic_ns()` at **line `2161`**; see also `record_enqueued_request` at **lines `2101–2130`** with `now_ns = time.monotonic_ns()` at **line `2112`**, `record_natural_completions` at **lines `2239–2302`** with `now_ns = time.monotonic_ns()` at **line `2252`**, and `record_external_finish` at **lines `2304–2345`** with `now_ns = time.monotonic_ns()` at **line `2318`**)
    - `validate_admission_trace`: **lines `2737–3811`** (specifically lines `3160–3184`: `same_client_engine_clock_domain` check comparing `ev_int_ts < expected_row.client_send_ns` and `fts + float_tol_ns < expected_row.client_send_ns`)
- **File 3**: `research/paper1-stochastic-service-queueing/src/paper1/nvidia_commands.py`
  - **Git Blob SHA**: `730acf88e95c8865a53a5d71887412c2f507f733` (5,441 lines)
  - **Function & Exact Lines**: `_resolve_explicit_client_clock_domain_id` at **lines `581–586`**
- **File 4**: `research/paper1-stochastic-service-queueing/src/paper1/nvidia_runtime.py`
  - **Git Blob SHA**: `5eca6b0176d6ebf1347575e05223e48d4235a082` (7,700 lines)
  - **Function & Exact Lines**: `build_request_rows_from_observations` at **lines `4054–4194`** (`client_clock_domain_id: str | None = None` at **lines `4058–4089`**)

#### 4.5.2 Exact Source Excerpts (`12a273c`)
From `src/paper1/backends/openai_stream.py:222`:
```python
        client_send_ns = time.perf_counter_ns()
```
From `src/paper1/vllm_admission.py:3160–3179`:
```python
                    row_clock_dom = getattr(
                        expected_row, "client_clock_domain_id", None
                    )
                    same_client_engine_clock_domain = (
                        type(row_clock_dom) is str
                        and bool(row_clock_dom.strip())
                        and row_clock_dom == config.clock_domain_id
                        and b_ev.clock_domain_id == config.clock_domain_id
                    )
                    if (
                        same_client_engine_clock_domain
                        and type(expected_row.client_send_ns) is int
                        and expected_row.client_send_ns > 0
                    ):
                        if (
                            ev_int_ts is not None
                            and ev_int_ts < expected_row.client_send_ns
                        ):
                            add_error("INVALID_TIMESTAMP_ORDER")
                            add_error("INCONSISTENT_POST_DECISION_STATE")
```

#### 4.5.3 End-to-End Call Path & Classification
- **Call Path**:
  1. `OpenAIStreamingBackend.generate()` (`openai_stream.py:222`) records `client_send_ns` via `time.perf_counter_ns()`.
  2. `VllmAdmissionCollector` (`vllm_admission.py:2161`) records engine event timestamps via `time.monotonic_ns()`.
  3. Upstream in `nvidia_commands.py:581–586` and `nvidia_runtime.py:4060–4089`, `client_clock_domain_id` is `None` unless explicitly configured. When `client_clock_domain_id is None`, `same_client_engine_clock_domain` (`vllm_admission.py:3163–3168`) is `False`, so client and engine clocks are never compared and all server queueing/service metrics ($W, S, T$) are computed strictly within the engine's `monotonic_ns` domain.
  4. However, if a caller sets `client_clock_domain_id = config.clock_domain_id`, `validate_admission_trace()` (`lines 3174–3184`) compares `ev_int_ts` (`monotonic_ns`) against `expected_row.client_send_ns` (`perf_counter_ns`).
- **Classification**: **Contract Ambiguity / Single-Validator Limitation (Guarded Upstream by `client_clock_domain_id=None` Default)**.

#### 4.5.4 Minimal Reproducer (`12a273c`)
- **Input**:
  - Using `events` from Gap 3 (`QUEUED` at `monotonic_ns = 1_000_000_000`) and `RequestRow` with `client_send_ns = 1_005_000_000`:
    - Case A: `client_clock_domain_id = None`
    - Case B: `client_clock_domain_id = "dom-1"` (matching `AdmissionConfig(clock_domain_id="dom-1")`).
- **Observed Output at `12a273c`**:
  - Case A: `validate_admission_trace` returns `valid=True, errors=()`.
  - Case B: `validate_admission_trace` returns `valid=False`, `errors=('INVALID_TIMESTAMP_ORDER', 'INCONSISTENT_POST_DECISION_STATE')`.
- **Expected Scientific Contract**: Use `time.monotonic_ns()` in `OpenAIStreamingBackend.generate()` so both client and engine share the same monotonic clock primitive on same-host runs.

---

### Gap 6: `validate_request_timing()` Partial-`None` Bypass on `QUALIFIED_SERVER` Rows and `parse_vllm_metrics()` Negative `mean_itl_ms` Coercion

#### 4.6.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **File 1**: `research/paper1-stochastic-service-queueing/src/paper1/latency.py`
  - **Git Blob SHA**: `8c9d7662e1c882f430d80379d7744771c3a10b42` (146 lines)
  - **Function & Exact Lines**: `validate_request_timing(record, tolerance_ms=0.01)` at **lines `114–146`**
- **File 2**: `research/paper1-stochastic-service-queueing/src/paper1/e0.py`
  - **Git Blob SHA**: `05aacecf35494b98bc73f60f2791587cfdeb8e59` (648 lines) — *located at `src/paper1/e0.py`, NOT `analysis/main/e0.py`*
  - **Functions & Exact Lines**:
    - `_validate_rows(rows, config)` at **lines `316–335`**
    - `_vllm_rows_qualified(rows, capability)` at **lines `338–345`**
- **File 3**: `research/paper1-stochastic-service-queueing/src/paper1/telemetry.py`
  - **Git Blob SHA**: `df1e4246dee71c245e591bc3ba0de0a045c1e53f` (226 lines)
  - **Functions & Exact Lines**:
    - `parse_vllm_metrics(raw)` at **lines `158–184`** (`tpot_ms=_valid_duration(raw.get("mean_itl_ms"))` at **line `180`**)
    - `qualify_server_timing(timing)` at **lines `187–226`**

#### 4.6.2 Exact Source Excerpts (`12a273c`)
From `src/paper1/latency.py:114–146`:
```python
def validate_request_timing(record: RequestRecord, tolerance_ms: float = 0.01) -> list[str]:
    """Return clock-order and qualified-server decomposition violations."""
    if not isfinite(tolerance_ms) or tolerance_ms < 0:
        raise ValueError("tolerance_ms must be finite and non-negative")

    errors = _client_timestamp_errors(record)
    if record.metric_qualification is MetricQualification.QUALIFIED_SERVER:
        if (
            record.server_total_ms is not None
            and record.server_queue_ms is not None
            and record.server_service_ms is not None
            and abs(record.server_total_ms - (record.server_queue_ms + record.server_service_ms))
            > tolerance_ms
        ):
            errors.append("server_total_ms != server_queue_ms + server_service_ms")
        if (
            record.server_service_ms is not None
            and record.server_ttft_after_schedule_ms is not None
            and record.server_decode_ms is not None
            and abs(
                record.server_service_ms
                - (record.server_ttft_after_schedule_ms + record.server_decode_ms)
            )
            > tolerance_ms
        ):
            errors.append(
                "server_service_ms != server_ttft_after_schedule_ms + server_decode_ms"
            )
    if record.server_tpot_ms is not None and (
        record.output_tokens_actual is None or record.output_tokens_actual <= 1
    ):
        errors.append("server_tpot_ms requires output_tokens_actual > 1")
    return errors
```
From `src/paper1/e0.py:338–345`:
```python
def _vllm_rows_qualified(
    rows: Sequence[object], capability: VllmCapabilityRecord | None
) -> bool:
    return bool(capability and capability.main_server_timing_qualified) and all(
        row.metric_qualification is MetricQualification.QUALIFIED_SERVER
        for row in rows
        if row.request_status.value == "COMPLETED"
    )
```
From `src/paper1/telemetry.py:174–184`:
```python
    provisional = ServerTiming(
        queue_ms=queue_ms,
        ttft_after_schedule_ms=ttft_ms,
        decode_ms=decode_ms,
        service_ms=service_ms,
        total_ms=total_ms,
        tpot_ms=_valid_duration(raw.get("mean_itl_ms")),
        source=_METRIC_SOURCE,
        qualification=provisional_qualification,
    )
    return replace(provisional, qualification=qualify_server_timing(provisional))
```

#### 4.6.3 End-to-End Call Path & Classification
- **Sub-Issue 6A (`validate_request_timing` & `e0.py` partial-`None` server metrics)**:
  - **Call Path**: In `src/paper1/latency.py:120–141`, when `record.metric_qualification is MetricQualification.QUALIFIED_SERVER`, the decomposition checks only execute if all three participating fields are `not None`. If any or all of `server_queue_ms`, `server_service_ms`, `server_ttft_after_schedule_ms`, `server_decode_ms` are `None` on a `QUALIFIED_SERVER` record, `validate_request_timing()` returns `[]`, and `e0._validate_rows()` (`src/paper1/e0.py:316–335`) and `e0._vllm_rows_qualified()` (`src/paper1/e0.py:338–345`) both pass the row.
  - **Classification**: **Confirmed Bug**.
- **Sub-Issue 6B (`parse_vllm_metrics` negative `mean_itl_ms` coercion on optional TPOT field)**:
  - **Call Path**: In `src/paper1/telemetry.py:13–17`, `_CORE_FIELDS` includes only `"queue_time_ms"`, `"time_to_first_token_ms"`, and `"generation_time_ms"`; `mean_itl_ms` / `tpot_ms` is an **optional** field (and `apply_server_metrics()` in `src/paper1/latency.py:92–99` derives `server_tpot_ms = metrics.decode_ms / (record.output_tokens_actual - 1)` for $N > 1$ without reading `ServerTiming.tpot_ms`). However, in `src/paper1/telemetry.py:180`, `parse_vllm_metrics()` passes `raw.get("mean_itl_ms")` through `_valid_duration()`, which converts an explicitly negative number (`-5.0`) to `None` before constructing `ServerTiming` and before `qualify_server_timing()` (`lines 191–197`, which checks `_TIMING_FIELDS` including `"tpot_ms"`) runs.
  - **Classification**: **Contract Ambiguity (Policy Choice on Corrupted Optional Metric — see Section 7.2)**.

#### 4.6.4 Minimal Reproducer (`12a273c`)
- **Input**:
  ```python
  from paper1.records import MetricQualification, RequestRecord, RequestStatus
  from paper1.latency import validate_request_timing
  from paper1.telemetry import parse_vllm_metrics

  rec = RequestRecord(
      schema_version="1.0", run_id="r1", request_id="q1", seed=42, workload_cell_id="c1",
      input_tokens=64, expected_input_tokens=64, output_tokens_max=16, deadline_ms=100.0,
      output_tokens_actual=16, request_status=RequestStatus.COMPLETED, finish_reason="length",
      client_send_ns=100, client_first_token_ns=200, client_received_ns=300,
      metric_source="vllm.per_request_metrics",
      metric_qualification=MetricQualification.QUALIFIED_SERVER,
      server_total_ms=10.0,
      server_queue_ms=None, server_service_ms=None,
      server_ttft_after_schedule_ms=None, server_decode_ms=None,
  )
  errs = validate_request_timing(rec)
  st = parse_vllm_metrics({
      "queue_time_ms": 1.0, "time_to_first_token_ms": 2.0,
      "generation_time_ms": 3.0, "mean_itl_ms": -5.0, "n": 1,
  })
  ```
- **Observed Output at `12a273c`**:
  - `errs == []` (zero errors reported for a `QUALIFIED_SERVER` record missing 4 of 5 core server timing fields).
  - `st.tpot_ms is None` and `st.qualification == MetricQualification.QUALIFIED_SERVER` (negative `mean_itl_ms: -5.0` coerced to `None` while the 5 core timing durations are valid).
- **Expected Scientific Contract**:
  - **Gap 6A**: `validate_request_timing()` must require all five core server timing fields (`server_total_ms`, `server_queue_ms`, `server_service_ms`, `server_ttft_after_schedule_ms`, `server_decode_ms`) to be non-`None` whenever `metric_qualification is MetricQualification.QUALIFIED_SERVER`.
  - **Gap 6B**: As analyzed in **Section 7.2**, `mean_itl_ms` / `tpot_ms` is optional when absent or `None` (e.g. $N=1$). For an explicitly present corrupted value (`raw.get("mean_itl_ms") is not None and _valid_duration(raw.get("mean_itl_ms")) is None`), the qualification contract must choose between **Policy Option 6B-1** (downgrade `provisional_qualification` to `MetricQualification.UNQUALIFIED_SERVER` so `parse_vllm_metrics` matches `qualify_server_timing`'s `_TIMING_FIELDS` check) and **Policy Option 6B-2** (preserve `QUALIFIED_SERVER` whenever the 5 mandatory core timing fields are valid, treating `_valid_duration` sanitization of optional `mean_itl_ms` as intentional).

---

### Gap 7: Inconsistent Floating-Point Deadline Tolerance (`t_val <= d_v` vs. `t_val <= d_v + 1e-12`) Across `evaluate.py`, `queue_models.py`, `latency.py`, and `uncertainty.py`

#### 4.7.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **File 1**: `research/paper1-stochastic-service-queueing/analysis/main/evaluate.py`
  - **Git Blob SHA**: `c2cfae1a4e79d06a73bb5feb35fcdfd0ba1e791f` (7,064 lines)
  - **Functions & Exact Lines**:
    - `evaluate_final` (**lines `1043–2886`**):
      - **Line `1525`**: `met_flag = 1.0 if t_val <= d_v else 0.0`
      - **Line `1640`**: `met = sum(1 for tv in sorted_t_obs if tv <= d_val)`
      - **Line `2694`**: `met_cnt = sum(1 for tv in sorted_t if tv <= d_v)`
    - `evaluate_selection_adequacy` (**lines `3897–4910`**):
      - **Line `4118`**: `met = 1.0 if t_val <= d_v + 1e-12 else 0.0`
    - `verify_selection_adequacy_report` (**lines `5327–5758`**):
      - **Line `5581`**: `met = 1.0 if t_v <= d_v + 1e-12 else 0.0`
- **File 2**: `research/paper1-stochastic-service-queueing/analysis/main/queue_models.py`
  - **Git Blob SHA**: `bddb41035ed13330816d130ef262a754ba5b7aa0` (847 lines)
  - **Functions & Exact Lines**:
    - `simulate_scenario_serial` (**lines `487–640`**, specifically line `589`): `rep_miss_by_d[d_key].append(sum(1 for t_val in totals if t_val > d_val) / n_m)`
    - `simulate_scenario_state` (**lines `643–827`**, specifically line `776`): `rep_miss_by_d[d_key].append(sum(1 for t_val in totals if t_val > d_val) / n_m)`
- **File 3**: `research/paper1-stochastic-service-queueing/src/paper1/latency.py`
  - **Git Blob SHA**: `8c9d7662e1c882f430d80379d7744771c3a10b42` (146 lines)
  - **Function & Exact Lines**: `derive_deadline_indicators` at **lines `57–87`** (specifically line `69`: `record.client_total_ms <= record.deadline_ms`, and line `79`: `record.server_total_ms <= record.deadline_ms`)
- **File 4**: `research/paper1-stochastic-service-queueing/analysis/main/uncertainty.py`
  - **Git Blob SHA**: `ef5f8903e0aaab28e3b5cb1818b25b20bb67dfde` (1,558 lines)
  - **Function & Exact Lines**: `classify_interval` at **lines `902–954`** (`if lo >= lower_bound and hi <= upper_bound:` at **line `936`**)

#### 4.7.2 Exact Source Excerpts (`12a273c`)
From `analysis/main/evaluate.py:1523–1527` (`evaluate_final`):
```python
                    for d_v in effective_deadlines:
                        dk = f"{d_v:.6f}"
                        met_flag = 1.0 if t_val <= d_v else 0.0
                        r_dl_lo[dk].append(met_flag)
                        r_dl_hi[dk].append(met_flag)
```
From `analysis/main/evaluate.py:4116–4120` (`evaluate_selection_adequacy`):
```python
                    for d_v in eff_deadlines:
                        dk = f"{d_v:.6f}"
                        met = 1.0 if t_val <= d_v + 1e-12 else 0.0
                        dl_lo_map[dk].append(met)
                        dl_hi_map[dk].append(met)
```
From `analysis/main/uncertainty.py:936–944` (`classify_interval`):
```python
    if lo >= lower_bound and hi <= upper_bound:
        geo_label = "PASS"
        geo_reason = "INTERVAL_WITHIN_THRESHOLD"
    elif hi < lower_bound or lo > upper_bound:
        geo_label = "FAIL"
        geo_reason = "INTERVAL_OUTSIDE_THRESHOLD"
    else:
        geo_label = "INCONCLUSIVE"
        geo_reason = "STRADDLES_THRESHOLD"
```

#### 4.7.3 End-to-End Call Path & Classification
- **Call Path**:
  1. In both `evaluate_final()` (`evaluate.py:1399`) and `evaluate_selection_adequacy()` (`evaluate.py:4083–4085`), when `"total_s"` is omitted or derived from `w_val + s_val` (e.g., `w_val = 0.1`, `s_val = 0.2`), IEEE-754 binary64 addition yields `t_val = 0.1 + 0.2 = 0.30000000000000004`.
  2. Against a deadline `d_v = 0.3`:
     - `evaluate_selection_adequacy()` (`evaluate.py:4118`) and `verify_selection_adequacy_report()` (`evaluate.py:5581`) test `t_val <= d_v + 1e-12`, returning **`1.0` (deadline met)**.
     - `evaluate_final()` (`evaluate.py:1525, 1640, 2694`), `simulate_scenario_serial()` (`queue_models.py:589`), `simulate_scenario_state()` (`queue_models.py:776`), and `derive_deadline_indicators()` (`latency.py:69, 79`) test `t_val <= d_v` (or `t_val > d_val` without `1e-12`), returning **`0.0` (deadline missed)**.
  3. Likewise, in `uncertainty.py:936`, `classify_interval()` tests `lo >= lower_bound and hi <= upper_bound` without tolerance, so `upper = 0.1 + 0.2 = 0.30000000000000004` against `upper_bound = 0.3` returns `("INCONCLUSIVE", ("STRADDLES_THRESHOLD",))` instead of `("PASS", ("INTERVAL_WITHIN_THRESHOLD",))`.
- **Classification**: **Confirmed Bug & Contract Ambiguity**.

#### 4.7.4 Minimal Reproducer (`12a273c`)
- **Input**:
  ```python
  from analysis.main.uncertainty import IntervalSummary, classify_interval

  w_val, s_val, d_v = 0.1, 0.2, 0.3
  t_val = w_val + s_val  # 0.30000000000000004
  met_evaluate_final = 1.0 if t_val <= d_v else 0.0
  met_selection_adequacy = 1.0 if t_val <= d_v + 1e-12 else 0.0
  iv = IntervalSummary(
      point=0.2, lower=0.1, upper=0.1 + 0.2, level=0.95,
      n_clusters=1, n_requested=100, n_usable=100, degenerate=False, flags=(),
  )
  lbl, reasons = classify_interval(iv, lower_bound=-0.3, upper_bound=0.3)
  ```
- **Observed Output at `12a273c`**:
  - `t_val == 0.30000000000000004`
  - `met_evaluate_final == 0.0` (`evaluate.py:1525, 1640, 2694`)
  - `met_selection_adequacy == 1.0` (`evaluate.py:4118, 5581`)
  - `lbl == "INCONCLUSIVE"`, `reasons == ("STRADDLES_THRESHOLD",)` (`uncertainty.py:936`)
- **Expected Scientific Contract**: Standardize all deadline comparisons across `evaluate.py`, `queue_models.py`, and `latency.py` to use a single consistent rule.

---

### Gap 8: Warmup-to-Measurement Boundary Leakage and `Q1-serial` vs. `Q1-state` Tie-Breaking Contradiction at $K=1$

#### 4.8.1 Verified Source Provenance (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)
- **File 1**: `research/paper1-stochastic-service-queueing/analysis/main/queue_models.py`
  - **Git Blob SHA**: `bddb41035ed13330816d130ef262a754ba5b7aa0` (847 lines)
  - **Functions & Exact Lines**:
    - `simulate_state`: **lines `376–465`**
      - Arrival tie-break sorting key: **line `401`** (`order.sort(key=lambda idx: (arr_list[idx], str(request_ids[idx]), idx))`)
    - `_prepare_scenario_attempts`: **lines `468–484`**
    - `simulate_scenario_serial`: **lines `487–640`**
      - Warmup loop & measurement loop sharing `free_at`: specifically lines `545–573`
    - `simulate_scenario_state`: **lines `643–827`**
      - `meas_origin_s` & `combined_arrivals` construction: specifically lines `712–724`
      - Call to `simulate_state(combined_arrivals, ..., request_ids=combined_req_ids)`: specifically lines `747–757`
- **File 2**: `research/paper1-stochastic-service-queueing/analysis/main/evaluate.py`
  - **Git Blob SHA**: `c2cfae1a4e79d06a73bb5feb35fcdfd0ba1e791f` (7,064 lines)
  - **Function & Exact Lines**: `build_queue_scenario` at **lines `264–477`** (`FROZEN_CONCRETE_SCHEDULE` branch at `298–414`; `meas_by_req_id` lookup and `ManifestIntegrityError` at lines `359–379`)
- **File 3**: `research/paper1-stochastic-service-queueing/src/paper1/nvidia_workload.py`
  - **Git Blob SHA**: `7d8ebcd84b9c8decfbdcf80afcd3c94c00e2af23` (1,643 lines)
  - **Function & Exact Lines**: `_iter_attempt_rows` at **lines `1202–1271`** (`"request_id": f"{run.run_id}-{phase.lower()}-{index:05d}"` at **line `1243`**)

#### 4.8.2 Exact Source Excerpts (`12a273c`)
From `analysis/main/queue_models.py:545–572` (`simulate_scenario_serial`):
```python
        if warm_attempts:
            for w_att in warm_attempts:
                arr_t = float(w_att.planned_offset_s)
                start_t = max(arr_t, free_at)
                svc_t = float(s0_sampler(w_att, rng))
                if svc_t <= 0.0 or not math.isfinite(svc_t):
                    raise ValueError(f"invalid warmup service draw: {svc_t}")
                free_at = start_t + svc_t
            meas_origin_s = max(
                float(warm_attempts[-1].planned_offset_s),
                float(policy.warmup_min_s),
            )

        waits: list[float] = []
        services: list[float] = []
        totals: list[float] = []
        for m_att in meas_attempts:
            arr_t = meas_origin_s + float(m_att.planned_offset_s)
            start_t = max(arr_t, free_at)
            wait_t = start_t - arr_t
            svc_t = float(s0_sampler(m_att, rng))
            if svc_t <= 0.0 or not math.isfinite(svc_t):
                raise ValueError(f"invalid measurement service draw: {svc_t}")
            free_at = start_t + svc_t
            tot_t = wait_t + svc_t
            waits.append(wait_t)
            services.append(svc_t)
            totals.append(tot_t)
```
From `analysis/main/queue_models.py:712–724` (`simulate_scenario_state`):
```python
    meas_origin_s = 0.0
    if warm_attempts:
        meas_origin_s = max(
            float(warm_attempts[-1].planned_offset_s),
            float(policy.warmup_min_s),
        )
    combined_attempts: list[PlannedAttempt] = [*warm_attempts, *meas_attempts]
    combined_arrivals: list[float] = [
        *(float(a.planned_offset_s) for a in warm_attempts),
        *(meas_origin_s + float(a.planned_offset_s) for a in meas_attempts),
    ]
    combined_req_ids: list[str] = [str(a.request_id) for a in combined_attempts]
    warm_count = len(warm_attempts)
```
From `analysis/main/queue_models.py:399–401` (`simulate_state`):
```python
    order = list(range(n))
    if request_ids is not None:
        order.sort(key=lambda idx: (arr_list[idx], str(request_ids[idx]), idx))
```

#### 4.8.3 End-to-End Call Path & Classification
- **Sub-Issue 8A (`Q1-serial` vs `Q1-state` contradiction at $K=1$ due to `request_id` tie-breaking at `meas_origin_s`)**:
  - **Call Path**:
    1. When `policy.warmup_min_s <= warm_attempts[-1].planned_offset_s` (for example, `warmup_min_s = 0.0`, `warm_attempts[-1].planned_offset_s = 0.0`) and `meas_attempts[0].planned_offset_s == 0.0`, `meas_origin_s` equals `warm_attempts[-1].planned_offset_s`.
    2. Consequently, in `simulate_scenario_state()` (`lines 719–722`), the last warmup attempt and the first measurement attempt have the **exact same arrival timestamp** `arr_t = meas_origin_s`.
    3. `simulate_scenario_serial()` (`lines 545–573`) executes all `warm_attempts` in a loop before `meas_attempts`, so the warmup request always enters service first (`[0.0, 5.0]`), and the measurement request waits `5.0 s`.
    4. `simulate_scenario_state()` (`lines 747–757`) passes `combined_arrivals` and `combined_req_ids` to `simulate_state()`, which sorts equal arrival timestamps by `str(request_ids[idx])` (`line 401`). Whenever `str(meas_att.request_id) < str(warm_att.request_id)` lexicographically (e.g., `"meas-0" < "warmup-0"`), **`simulate_state()` admits the measurement request BEFORE the warmup request**!
    5. As a result, at $K = 1$ (where `Q1-serial` and `Q1-state` represent the exact same single-server FCFS queue), `simulate_scenario_serial()` returns `mean_wait_s = 5.0` while `simulate_scenario_state()` returns `mean_wait_s = 0.0`!
  - **Classification**: **Confirmed Bug**.
- **Sub-Issue 8B (Warmup service carryover across `meas_origin_s`)**:
  - **Call Path**: Both `simulate_scenario_serial` (`lines 553–556`) and `simulate_scenario_state` (`lines 714–717`) define `meas_origin_s = max(float(warm_attempts[-1].planned_offset_s), float(policy.warmup_min_s))` based on warmup *arrival* time rather than warmup *completion* time.
  - **Classification**: **Contract Ambiguity** (coupled with **Confirmed Bug 8A**).
- **Sub-Issue 8C (`build_queue_scenario` rejects warmup records in `bundle["records"]`)**:
  - **Call Path**: In `analysis/main/evaluate.py:359–379`, `build_queue_scenario()` only populates `meas_by_req_id` for `MEASUREMENT` attempts in `planned_schedule`, and raises `ManifestIntegrityError` (`line 377`) if `bundle["records"]` includes any `WARMUP` record.
  - **Classification**: **Single-Validator Limitation / Contract Ambiguity**.

#### 4.8.4 Minimal Reproducer (`12a273c`) — Direct & Campaign-Valid `POISSON_RHO` (`build_queue_scenario`)
- **Input (Campaign-Valid `stage="E3"`, `arrival_mode="POISSON_RHO"`, Official Workload Request IDs)**:
  In `src/paper1/nvidia_workload.py:1243` (`_iter_attempt_rows` at `1202–1271`), every campaign schedule names warmup and measurement request IDs as `f"{run.run_id}-{phase.lower()}-{index:05d}"` (`f"{run_id}-warmup-00000"` and `f"{run_id}-measurement-00000"`). Because `'m' < 'w'` in ASCII, `f"{run_id}-measurement-00000" < f"{run_id}-warmup-00000"` always holds when a `QueueScenario` is constructed via `build_queue_scenario()` (`analysis/main/evaluate.py:264–477`, `FROZEN_CONCRETE_SCHEDULE` branch at `298–414`):
  ```python
  from analysis.main.evaluate import build_queue_scenario, canonical_schedule_rows_sha256
  from analysis.main.queue_models import simulate_scenario_serial, simulate_scenario_state
  from analysis.main.service_model import QueuePolicy

  run_id = "e3-main7b-poisson-rho-050-r1"
  planned_schedule = [
      {"attempt_index": 0, "request_id": f"{run_id}-warmup-00000", "phase": "WARMUP",
       "planned_offset_s": 0.0, "input_tokens": 64, "output_max_tokens": 8,
       "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"},
      {"attempt_index": 0, "request_id": f"{run_id}-measurement-00000", "phase": "MEASUREMENT",
       "planned_offset_s": 0.0, "input_tokens": 64, "output_max_tokens": 8,
       "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"},
  ]
  sched_sha = canonical_schedule_rows_sha256(planned_schedule)
  bundle = {
      "run_id": run_id, "model_id": "main7b", "stage": "E3", "split": "FINAL",
      "arrival_mode": "POISSON_RHO", "generation_mode": "FIXED_LENGTH",
      "rho_target": 0.5, "planned_rate_rps": 1.0, "schedule_sha256": sched_sha,
      "planned_schedule": planned_schedule,
      "records": [{
          "attempt_index": 0, "request_id": f"{run_id}-measurement-00000",
          "split": "FINAL", "phase": "MEASUREMENT", "input_tokens": 64,
          "output_max_tokens": 8, "output_tokens": 8, "task_class": "SYNTHETIC_RETRIEVAL",
          "generation_mode": "FIXED_LENGTH", "completed": True, "state_qualified": True,
          "c_adm": 1, "q_adm": 0, "wait_s": 5.0, "service_s": 5.0, "total_s": 10.0,
      }],
  }
  qpol = QueuePolicy(
      arrival_source="FROZEN_CONCRETE_SCHEDULE",
      initial_condition="FROZEN_WARMUP_PREFIX_MIN",
      mc_replications=4, base_seed=20261013, warmup_min_s=0.0, warmup_min_completions=1,
      final_schedule_sha256_by_run={run_id: sched_sha},
      q1_state_contract={"status": "FROZEN_WP5", "K": 1, "max_supported_c_adm": 16},
  )
  scen = build_queue_scenario(bundle, queue_policy=qpol)
  pred_ser = simulate_scenario_serial(scen, lambda att, rng: 5.0, policy=qpol, deadlines_s=(6.0,))
  pred_sta = simulate_scenario_state(scen, lambda att, c, q, rng: 5.0, policy=qpol, deadlines_s=(6.0,))
  ```
- **Observed Output at `12a273c`**:
  - `scen.arrival_mode == "POISSON_RHO"` (`scen.arrival_mode in qpol.q0_applicable_arrival_modes` is `True`)
  - `pred_ser.mean_wait_s == 5.0`, `pred_ser.mean_total_s == 10.0`, `pred_ser.miss_prob_by_deadline == {'6': 1.0}`
  - `pred_sta.mean_wait_s == 0.0`, `pred_sta.mean_total_s == 5.0`, `pred_sta.miss_prob_by_deadline == {'6': 0.0}`
  - Furthermore, passing `bundle` directly into `evaluate_final()` (`analysis/main/evaluate.py:1872, 1925`) produces `strata[...]["queue_ladder"]["Q1-serial"]["mean_wait_s"] == 0.34989127133577963` vs. `strata[...]["queue_ladder"]["Q1-state"]["mean_wait_s"] == 0.0`.
- **Expected Scientific Contract**: `simulate_scenario_state()` must order warmup attempts strictly ahead of measurement attempts (or tie-break by `idx` before `str(request_ids[idx])` when combining warmup and measurement attempts) so that at $K=1$, `Q1-serial` and `Q1-state` produce identical trajectories.

---

## 5. Self-Contained Independent Verification Script (`12a273c2e86ab865ef0ed695c2c95c43e8200194`)

Any reviewer can run the following self-contained command on commit `12a273c2e86ab865ef0ed695c2c95c43e8200194` to verify every Git blob SHA, byte count, line count, AST function range, and minimal reproducer in this report:

```bash
PYTHONPATH=research/paper1-stochastic-service-queueing:research/paper1-stochastic-service-queueing/src \
  research/paper1-stochastic-service-queueing/.venv/bin/python - <<'PY'
import ast
import subprocess
from analysis.main.evaluate import build_queue_scenario, canonical_schedule_rows_sha256
from analysis.main.length_model import fit_length, pmf
from analysis.main.service_model import (
    QueuePolicy,
    S0Policy,
    fit_s0,
    fit_service,
    online_mixture_components,
    select_s0_training_rows,
)
from analysis.main.queue_models import (
    simulate_scenario_serial,
    simulate_scenario_state,
)
from analysis.main.uncertainty import IntervalSummary, classify_interval
from paper1.records import (
    GenerationMode,
    MetricQualification,
    RequestRecord,
    RequestStatus,
)
from paper1.latency import validate_request_timing
from paper1.telemetry import parse_vllm_metrics
from paper1.vllm_admission import (
    AdmissionConfig,
    AdmissionEvent,
    RequestRow,
    join_state,
    validate_admission_trace,
)
from paper1.nvidia_runtime import build_request_rows_from_observations

COMMIT = "12a273c2e86ab865ef0ed695c2c95c43e8200194"

# 1. Verify exact blob SHAs, byte counts, and line counts for all 19 files in Section 1
EXPECTED_BLOBS = {
    "research/paper1-stochastic-service-queueing/analysis/main/__init__.py": ("7b35ca4980fd4e631e4e829bf05bd2bcacb18198", 73, 1),
    "research/paper1-stochastic-service-queueing/analysis/main/length_model.py": ("c6975a8a4b4ee621326d9770c187d04e4c560997", 9029, 271),
    "research/paper1-stochastic-service-queueing/analysis/main/service_model.py": ("1db794c2edc1383ede9bf6c3e4e06ba47873a0ad", 148070, 3549),
    "research/paper1-stochastic-service-queueing/analysis/main/queue_models.py": ("bddb41035ed13330816d130ef262a754ba5b7aa0", 30608, 847),
    "research/paper1-stochastic-service-queueing/analysis/main/evaluate.py": ("c2cfae1a4e79d06a73bb5feb35fcdfd0ba1e791f", 323866, 7064),
    "research/paper1-stochastic-service-queueing/analysis/main/uncertainty.py": ("ef5f8903e0aaab28e3b5cb1818b25b20bb67dfde", 62770, 1558),
    "research/paper1-stochastic-service-queueing/analysis/main/probability_scores.py": ("b396162601ff843e7164ba839104106eee35bba1", 44491, 1080),
    "research/paper1-stochastic-service-queueing/src/paper1/e0.py": ("05aacecf35494b98bc73f60f2791587cfdeb8e59", 23453, 648),
    "research/paper1-stochastic-service-queueing/src/paper1/latency.py": ("8c9d7662e1c882f430d80379d7744771c3a10b42", 5573, 146),
    "research/paper1-stochastic-service-queueing/src/paper1/telemetry.py": ("df1e4246dee71c245e591bc3ba0de0a045c1e53f", 8674, 226),
    "research/paper1-stochastic-service-queueing/src/paper1/records.py": ("5c95c52945fba56f704ef1cd1c1eb4a1ae78721a", 8345, 222),
    "research/paper1-stochastic-service-queueing/src/paper1/vllm_admission.py": ("6f5fc99028443e888d36b7211552aabdc48b37a3", 189592, 4710),
    "research/paper1-stochastic-service-queueing/src/paper1/nvidia_runtime.py": ("5eca6b0176d6ebf1347575e05223e48d4235a082", 349432, 7700),
    "research/paper1-stochastic-service-queueing/src/paper1/nvidia_qualification.py": ("690e78d91299f5668aed43c2500ef6caac111ead", 148400, 3650),
    "research/paper1-stochastic-service-queueing/src/paper1/nvidia_calibration.py": ("f15979bc12425c233b745288f9e5e4a5a83838e4", 68911, 1699),
    "research/paper1-stochastic-service-queueing/src/paper1/nvidia_commands.py": ("730acf88e95c8865a53a5d71887412c2f507f733", 228789, 5441),
    "research/paper1-stochastic-service-queueing/src/paper1/backends/openai_stream.py": ("7e7651b14f8e2e63ad2ee94d5628ab45fdef9440", 25171, 595),
    "research/paper1-stochastic-service-queueing/src/paper1/engine_overhead_analysis.py": ("145fe21a93bd9a94221feeaa81a3e77669629ec9", 21289, 519),
    "research/paper1-stochastic-service-queueing/src/paper1/nvidia_workload.py": ("7d8ebcd84b9c8decfbdcf80afcd3c94c00e2af23", 71436, 1643),
}
for path, (exp_sha, exp_bytes, exp_lines) in EXPECTED_BLOBS.items():
    sha = subprocess.check_output(["git", "rev-parse", f"{COMMIT}:{path}"], text=True).strip()
    raw = subprocess.check_output(["git", "show", f"{COMMIT}:{path}"])
    src = raw.decode("utf-8")
    lines = len(src.splitlines())
    assert sha == exp_sha, f"SHA mismatch for {path}: {sha} != {exp_sha}"
    assert len(raw) == exp_bytes, f"Byte count mismatch for {path}: {len(raw)} != {exp_bytes}"
    assert lines == exp_lines, f"Line count mismatch for {path}: {lines} != {exp_lines}"
    ast.parse(src)

# Gap 1
train_g1 = [
    {
        "split": "TRAIN", "generation_mode": "NATURAL_EOS", "input_tokens": 128,
        "output_tokens": 4, "output_max_tokens": 8, "c_adm": 1, "q_adm": 0,
        "task_class": "SYNTHETIC_RETRIEVAL", "service_s": 0.04 + 0.001 * i,
    }
    for i in range(10)
]
lm_g1 = fit_length(train_g1)
x_g1 = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "NATURAL_EOS"}
z_g1 = {"c_adm": 1, "q_adm": 0}
p_g1 = pmf(lm_g1, x_g1, z_g1, 8)
sm_g1 = fit_service(train_g1, family="lognormal")
specs_g1, probs_g1 = online_mixture_components(sm_g1, lm_g1, x_g1, z_g1, 8)
assert len(p_g1) == 9 and p_g1[0] > 0.0 and probs_g1[0] == p_g1[0]

# Gap 2
rows_g2 = [
    {"run_id": "r1", "request_id": "warm-1", "split": "TRAIN", "phase": "WARMUP", "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1", "c_adm": 1, "q_adm": 0, "generation_mode": "FIXED_LENGTH", "input_tokens": 64, "output_max_tokens": 16, "output_tokens": 16, "service_s": 0.5, "task_class": "SYNTHETIC_RETRIEVAL"},
    {"run_id": "r1", "request_id": "meas-over-cap", "split": "TRAIN", "phase": "MEASUREMENT", "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1", "c_adm": 1, "q_adm": 0, "generation_mode": "NATURAL_EOS", "input_tokens": 64, "output_max_tokens": 32, "output_tokens": 100, "service_s": 1.2, "task_class": "SYNTHETIC_RETRIEVAL"},
    {"run_id": "r1", "request_id": "meas-zero", "split": "TRAIN", "phase": "MEASUREMENT", "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1", "c_adm": 1, "q_adm": 0, "generation_mode": "NATURAL_EOS", "input_tokens": 64, "output_max_tokens": 32, "output_tokens": 0, "service_s": 0.2, "task_class": "SYNTHETIC_RETRIEVAL"},
]
pol_g2 = S0Policy(min_rows_per_mode=1)
elig_g2 = select_s0_training_rows(rows_g2, policy=pol_g2)
s0_res_g2 = fit_s0(elig_g2, winning_family="lognormal", policy=pol_g2)
assert elig_g2.status == "ELIGIBLE" and len(elig_g2.eligible_rows) == 3 and s0_res_g2.status == "FROZEN_S0"

# Gap 3 & Gap 5
rrows_3a = build_request_rows_from_observations([{"request_id": "r1", "completed": True, "max_tokens": 16, "output_tokens": 16}])
rrows_3b = build_request_rows_from_observations([{"request_id": "r1", "completed": True, "max_tokens": 16, "output_tokens": 16, "finish_reason": None}])
assert rrows_3a[0].finish_reason == "length" and rrows_3b[0].finish_reason is None and rrows_3b[0].client_clock_domain_id is None

events_g3 = [
    AdmissionEvent("req-1", "eng-1", "QUEUED", None, 1_000_000_000, "dom-1", (), ("eng-1",), (), None, external_request_id="resp-1", native_queued_ns=1_000_000_000, event_seq=0),
    AdmissionEvent("req-1", "eng-1", "FIRST_SCHEDULED", "dec-1", 1_001_000_000, "dom-1", ("eng-1",), (), (), None, external_request_id="resp-1", native_scheduled_ns=1_001_000_000, event_seq=1),
    AdmissionEvent("req-1", "eng-1", "COMPLETED", None, 1_005_000_000, "dom-1", (), (), (), "length", external_request_id="resp-1", native_output_envelope_ns=1_005_000_000, pre_finish_status="RUNNING", event_seq=2),
]
row_g3 = RequestRow(
    request_id="req-1", response_id="resp-1", engine_request_id="eng-1",
    generation_mode=GenerationMode.FIXED_LENGTH, output_tokens_max=16, output_tokens_actual=16,
    request_status=RequestStatus.COMPLETED, finish_reason=None,
    api_queue_ms=1.0, api_ttft_after_schedule_ms=1.0, api_decode_ms=3.0,
    client_send_ns=1_005_000_000, client_clock_domain_id=None,
)
adm_cfg = AdmissionConfig(clock_domain_id="dom-1", require_bc_source_identity=False)
val_g3 = validate_admission_trace(events_g3, [row_g3], adm_cfg)
joined_g3 = join_state([row_g3], val_g3)
assert val_g3.valid is True and joined_g3[0].fixed_length_achieved is True

row_g5_same_dom = RequestRow(
    request_id="req-1", response_id="resp-1", engine_request_id="eng-1",
    generation_mode=GenerationMode.FIXED_LENGTH, output_tokens_max=16, output_tokens_actual=16,
    request_status=RequestStatus.COMPLETED, finish_reason="length",
    api_queue_ms=1.0, api_ttft_after_schedule_ms=1.0, api_decode_ms=3.0,
    client_send_ns=1_005_000_000, client_clock_domain_id="dom-1",
)
val_g5 = validate_admission_trace(events_g3, [row_g5_same_dom], adm_cfg)
assert "INVALID_TIMESTAMP_ORDER" in val_g5.errors

# Gap 6
rec_g6 = RequestRecord(
    schema_version="1.0", run_id="r1", request_id="q1", seed=42, workload_cell_id="c1",
    input_tokens=64, expected_input_tokens=64, output_tokens_max=16, deadline_ms=100.0,
    output_tokens_actual=16, request_status=RequestStatus.COMPLETED, finish_reason="length",
    client_send_ns=100, client_first_token_ns=200, client_received_ns=300,
    metric_source="vllm.per_request_metrics",
    metric_qualification=MetricQualification.QUALIFIED_SERVER,
    server_total_ms=10.0, server_queue_ms=None, server_service_ms=None,
    server_ttft_after_schedule_ms=None, server_decode_ms=None,
)
assert validate_request_timing(rec_g6) == []
st_g6 = parse_vllm_metrics({"queue_time_ms": 1.0, "time_to_first_token_ms": 2.0, "generation_time_ms": 3.0, "mean_itl_ms": -5.0, "n": 1})
assert st_g6.tpot_ms is None and st_g6.qualification is MetricQualification.QUALIFIED_SERVER

# Gap 7
t_val = 0.1 + 0.2
d_val = 0.3
assert (1.0 if t_val <= d_val else 0.0) == 0.0
assert (1.0 if t_val <= d_val + 1e-12 else 0.0) == 1.0
iv_summary = IntervalSummary(point=0.2, lower=0.1, upper=0.1 + 0.2, level=0.95, n_clusters=1, n_requested=100, n_usable=100, degenerate=False, flags=())
lbl_g7, rsn_g7 = classify_interval(iv_summary, lower_bound=-0.3, upper_bound=0.3)
assert lbl_g7 == "INCONCLUSIVE" and "STRADDLES_THRESHOLD" in rsn_g7

# Gap 8 (Campaign-valid POISSON_RHO scenario built via build_queue_scenario)
run_id_g8 = "e3-main7b-poisson-rho-050-r1"
sched_g8 = [
    {"attempt_index": 0, "request_id": f"{run_id_g8}-warmup-00000", "phase": "WARMUP", "planned_offset_s": 0.0, "input_tokens": 64, "output_max_tokens": 8, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"},
    {"attempt_index": 0, "request_id": f"{run_id_g8}-measurement-00000", "phase": "MEASUREMENT", "planned_offset_s": 0.0, "input_tokens": 64, "output_max_tokens": 8, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"},
]
sha_g8 = canonical_schedule_rows_sha256(sched_g8)
qpol_g8 = QueuePolicy(
    arrival_source="FROZEN_CONCRETE_SCHEDULE", initial_condition="FROZEN_WARMUP_PREFIX_MIN",
    mc_replications=4, base_seed=20261013, warmup_min_s=0.0, warmup_min_completions=1,
    final_schedule_sha256_by_run={run_id_g8: sha_g8},
    q1_state_contract={"status": "FROZEN_WP5", "K": 1, "max_supported_c_adm": 16},
)
bundle_g8 = {
    "run_id": run_id_g8, "model_id": "main7b", "stage": "E3", "split": "FINAL",
    "arrival_mode": "POISSON_RHO", "generation_mode": "FIXED_LENGTH", "rho_target": 0.5,
    "planned_rate_rps": 1.0, "schedule_sha256": sha_g8, "planned_schedule": sched_g8,
    "records": [{"attempt_index": 0, "request_id": f"{run_id_g8}-measurement-00000", "split": "FINAL", "phase": "MEASUREMENT", "input_tokens": 64, "output_max_tokens": 8, "output_tokens": 8, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH", "completed": True, "c_adm": 1, "q_adm": 0, "wait_s": 5.0, "service_s": 5.0, "total_s": 10.0}],
}
scen_g8 = build_queue_scenario(bundle_g8, queue_policy=qpol_g8)
pred_ser = simulate_scenario_serial(scen_g8, lambda att, rng: 5.0, policy=qpol_g8, deadlines_s=(6.0,))
pred_sta = simulate_scenario_state(scen_g8, lambda att, c, q, rng: 5.0, policy=qpol_g8, deadlines_s=(6.0,))
assert scen_g8.arrival_mode == "POISSON_RHO" and pred_ser.mean_wait_s == 5.0 and pred_sta.mean_wait_s == 0.0
print("ALL 19 BLOB SHAS, BYTE COUNTS, LINE COUNTS, AND GAPS 1-8 REPRODUCERS VERIFIED SUCCESSFULLY AT 12a273c2e86ab865ef0ed695c2c95c43e8200194!")
PY
```

---

## 6. Architectural Guardrails & Mathematical Invariants Preserved for Future Workstreams (R3)

In accordance with the review decision, **production code under `src/paper1/` and `analysis/main/` is NOT modified in Phase 1** and remains strictly separated from the frozen campaign and Draft PR #2. When any future implementation workstream is authorized, the following mathematical invariants must be enforced:

1. **Non-Work-Conserving Admission Invariant**:
   $$C_{\text{adm}}(t) < K \quad \not\implies \quad Q_{\text{adm}}(t) = 0$$
   In vLLM continuous batching, KV-cache token budget exhaustion, `max_num_batched_tokens`, or scheduler step cadence can hold waiting requests in `Q_adm` even when active running sequences $C_{\text{adm}} < K$. All runtime and admission validators (`src/paper1/vllm_admission.py`, `src/paper1/nvidia_runtime.py`) must preserve this non-implication and never assert `C_adm < K => Q_adm == 0`.
2. **Non-Nested Information Sets & Anti-Leakage Filtration Structure**:
   Per-request conditional service models and open-loop queueing simulators operate on **distinct, non-nested** information sets ($\mathcal{I}_{\text{adm},i} \not\subset \mathcal{I}_{\text{Q1}}$ and $\mathcal{I}_{\text{Q1}} \not\subset \mathcal{I}_{\text{adm},i}$):
   - **Arrival-Time Request Marks ($\mathcal{I}_{\text{arr},i}$)**:
     $$\mathcal{I}_{\text{arr},i} = \sigma\bigl(L_{\text{in},i}, M_i, \text{task\_class}_i, \text{generation\_mode}_i, \hat{\theta}\bigr)$$
   - **Measured Admission-Time Conditional Service Information Set ($\mathcal{I}_{\text{adm},i}$, used by `S1-online`)**:
     $$\mathcal{I}_{\text{adm},i} = \sigma\Bigl(\mathcal{I}_{\text{arr},i},\; C_{\text{adm}}^{\text{obs}}(a_i),\; Q_{\text{adm}}^{\text{obs}}(a_i)\Bigr)$$
     Conditions on the **measured** engine admission state $(C_{\text{adm}}^{\text{obs}}(a_i), Q_{\text{adm}}^{\text{obs}}(a_i))$ observed when request $i$ is scheduled (`analysis/main/evaluate.py:1405–1466`), without observing realized output length $N_i^{\text{actual}}$ or service duration $S_i^{\text{obs}}$.
   - **Post-Completion Diagnostic / Oracle Information Set ($\mathcal{I}_{\text{diag},i}$, used by `S1-oracle`)**:
     $$\mathcal{I}_{\text{diag},i} = \sigma\Bigl(\mathcal{I}_{\text{adm},i},\; N_i^{\text{actual}},\; \text{realized engine step metrics}\Bigr)$$
     Note that for conditional service modeling on request $i$, $\mathcal{I}_{\text{arr},i} \subset \mathcal{I}_{\text{adm},i} \subset \mathcal{I}_{\text{diag},i}$.
   - **Open-Loop Queueing Simulation Information Set ($\mathcal{I}_{\text{Q1}}$, used by `Q0`, `Q1-serial`, `Q1-state`)**:
     $$\mathcal{I}_{\text{Q1}} = \sigma\bigl(\text{frozen schedule},\; \text{fitted parameters } \hat{\theta},\; \text{simulation RNG}\bigr)$$
     In `Q1-state` (`analysis/main/evaluate.py:1897–1918`, `analysis/main/queue_models.py:643–827`), the admission state $(C_{\text{adm}}^{\text{sim}}, Q_{\text{adm}}^{\text{sim}})$ is **simulated endogenously** from the frozen schedule and Monte Carlo RNG rather than read from measured holdout records. Consequently, $\mathcal{I}_{\text{Q1}}$ is **not** a superset of $\mathcal{I}_{\text{adm},i}$ and must contain **zero measured holdout outcomes or states** ($C_{\text{adm}}^{\text{obs}}, Q_{\text{adm}}^{\text{obs}}, W^{\text{obs}}, S^{\text{obs}}, T^{\text{obs}}, N^{\text{actual}}, a_i^{\text{obs}}$). This invariance is directly verified by `test_filtration_separation_q1_is_invariant_to_measured_holdout_admission_and_outcomes`.
3. **Legitimate Role of `SELECTION` Split in `select_service_family()`**:
   In `analysis/main/service_model.py:1678–1787`, `select_service_family()` validates `TRAIN` and `SELECTION` splits via `require_split()` (`lines 1696–1697`), groups `SELECTION` rows by `run_id` (`lines 1699–1701`), fits candidate parametric families on `TRAIN` via `fit_service(train, fam, cfg)` (`line 1712`), and scores them on `SELECTION` via `_score_fitted_family_on_selection()` (`lines 1720–1725` and refinement retry at `lines 1745–1750`). `SELECTION` is the validation/model-selection split, whereas `FINAL` (`require_split` raising `FinalSplitLeakageError` at `length_model.py:32–33`) is the held-out test split.
4. **SimPy Isolation & Monte Carlo Uncertainty Reporting**:
   Any future SimPy validation harness must live in a standalone validation module without altering frozen `Q0`/`Q1` outputs in `analysis/main/queue_models.py`, and must report Monte Carlo standard errors ($\text{SE} = s/\sqrt{R}$) and 95% confidence intervals rather than fixed-seed point comparisons.

---

## 7. Phase 1 Measurement Integrity — Decision Records, Contract Analyses & Regression Test Matrix

---

### 7.1 Decision Record for Gap 1: Support of $N$, $N=0$ Runtime Handling, and EOS vs. Cap Censoring at $N=M$

1. **Canonical Support of $N$ for Completed Requests & Handling of $N=0$**:
   - **Upstream Runtime Enforcement**: Both `OpenAIStreamingBackend.generate()` (`src/paper1/backends/openai_stream.py:332–334`) and `NvidiaRuntime.execute_run()` (`src/paper1/nvidia_runtime.py:7443–7446`) explicitly fail/reject any `NATURAL_EOS` request with `output_tokens_actual <= 0` or `output_tokens_actual > output_tokens_max` (`request_status = RequestStatus.FAILED`, `req_completed = False`, `cancelled_count += 1`). Moreover, a 0-token response has no first-token timestamp (`ttft_after_schedule_ms`) and cannot satisfy `QUALIFIED_SERVER` timing decomposition.
   - **Decision**: For all completed requests (`completed == True` / `RequestStatus.COMPLETED`), the probability support of output length $N$ given $(X, Z, M)$ with cap $M \ge 1$ is strictly:
     $$P(N = n \mid X, Z, M), \qquad n \in \{1, 2, \dots, M\}, \qquad \sum_{n=1}^{M} P(N = n \mid X, Z, M) = 1$$
     Any runtime attempt that terminates with $0$ generated tokens is a non-completed attempt (`completed = False`) and is accounted for in the attempt-completion / censoring bounds (`evaluate.py:1637–1644`), never in the completed-request conditional distribution $P(N = n \mid X, Z, M)$.
2. **Why Mechanical Post-Hoc Renormalization of `pmf()` Is Mathematically Unsound**:
   - At `12a273c`, `fit_length()` (`analysis/main/length_model.py:167–173`) iterates over `for step_n in range(limit_step):` starting at `step_n = 0`. Every training row injects a synthetic step `step_n = 0` with `hazard_y = 0.0` into `hazard_X`, which shifts the feature standardization vectors (`feature_means`, `feature_stds` at `lines 180–194`) and biases the L2-penalized logistic regression parameter vector $w$ (`lines 204–223`).
   - Merely zeroing `probs[0]` and dividing `probs[1..M]` by `sum(probs[1..M])` inside `pmf()` would leave `fit_length()` trained on the invalid `step_n = 0` pseudo-observations. Instead, the discrete hazard index set must be restricted to $n \ge 1$ in **both** `fit_length()` and `pmf()`.
3. **EOS Termination at $N=M$ (`finish_reason == "stop"`) vs. Cap Censoring at $N=M$ (`finish_reason == "length"`)**:
   - Let $N^* \in \{1, 2, \dots\}$ denote the latent unconstrained EOS stopping length, with discrete hazard $h_n(X, Z, M) = P(N^* = n \mid N^* \ge n, X, Z, M)$ for $n \ge 1$, and observed length $N = \min(N^*, M)$.
   - Under right-censoring at cap $M$, the predicted PMF on $\{1, \dots, M\}$ is:
     $$P(N = n \mid X, Z, M) = h_n \prod_{k=1}^{n-1} (1 - h_k) \quad (1 \le n \le M-1), \qquad P(N = M \mid X, Z, M) = \prod_{k=1}^{M-1} (1 - h_k)$$
     which sums to $1$ identically over $n \in \{1, \dots, M\}$ without post-hoc renormalization.
   - **Censoring Likelihood Options at Step $n = M$**:
     - **Option 1-A (Within-Cap Hazard over Steps $n \in \{1, \dots, M-1\}$)**: Both `finish_reason == "stop"` at $N=M$ and `finish_reason == "length"` at $N=M$ survived steps $k = 1, \dots, M-1$ ($N \ge M$), so each contributes $y_1 = \dots = y_{M-1} = 0$ over $k \in \{1, \dots, M-1\}$, and no step $k = M$ is included in the likelihood. This is exact whenever $h_k$ is only evaluated at $k \in \{1, \dots, M-1\}$.
     - **Option 1-B (Full Latent EOS Hazard over Steps $n \in \{1, \dots, M\}$ with `finish_reason` Censoring Indicator $\delta_i = \mathbb{I}[\text{finish\_reason}_i == \text{"stop"}]$)**: When pooling across caps $M \in \{M_1, M_2, \dots\}$, an observation reaching $N_i = M_i$ with `finish_reason == "stop"` ($\delta_i = 1$) is an uncensored EOS event at step $M_i$ (contributing $y_1 = \dots = y_{M_i-1} = 0, y_{M_i} = 1$), whereas $N_i = M_i$ with `finish_reason == "length"` ($\delta_i = 0$) is right-censored at cap $M_i$ (contributing $y_1 = \dots = y_{M_i-1} = 0$, or $y_{M_i} = 0$ if EOS is checked prior to length truncation on token $M_i$).
   - **Recommendation**: Require explicit sign-off between **Option 1-A** (minimal change to schema: training rows do not require `finish_reason`, loop becomes `range(1, limit_step)` with `limit_step = cap_m if obs_n >= cap_m else obs_n + 1`) and **Option 1-B** (uses `finish_reason` when present at $N=M$) as a formal **Methodology Amendment** before modifying `analysis/main/length_model.py`.

---

### 7.2 Qualification Contract Analysis for Gap 6B: Is `mean_itl_ms` / `TPOT` Mandatory or Optional?

A cross-module audit of `src/paper1/telemetry.py`, `src/paper1/records.py`, `src/paper1/latency.py`, and `tests/test_telemetry.py` establishes the exact qualification contract:

1. **Mandatory Core Fields for `QUALIFIED_SERVER`**:
   - In `src/paper1/telemetry.py:13–17` (`_CORE_FIELDS`), only three raw vLLM metric fields are mandatory: `"queue_time_ms"`, `"time_to_first_token_ms"`, and `"generation_time_ms"`.
   - In `src/paper1/telemetry.py:124–125` (`_all_core_fields_observed`) and `199–226` (`qualify_server_timing`), a record qualifies as `QUALIFIED_SERVER` if and only if the five core durations (`queue_ms`, `ttft_after_schedule_ms`, `decode_ms`, `service_ms`, `total_ms`) are finite, non-negative, and satisfy $S = \text{TTFT}_{\text{post}} + \text{Decode}$ and $T = W + S$ within $10^{-9}\text{ ms}$.
2. **`mean_itl_ms` / `tpot_ms` Is an Optional Metric**:
   - **Single-Token Requests ($N = 1$)**: Inter-token latency (`TPOT`) is undefined when `output_tokens_actual == 1`. In `src/paper1/latency.py:92–99` (`apply_server_metrics`) and `142–145` (`validate_request_timing`), `server_tpot_ms` **must** be `None` whenever `output_tokens_actual <= 1` (`"server_tpot_ms requires output_tokens_actual > 1"`).
   - **Derivation in `apply_server_metrics()`**: When `output_tokens_actual > 1` and `metrics.decode_ms is not None`, `apply_server_metrics()` (`src/paper1/latency.py:98`) computes `server_tpot_ms = metrics.decode_ms / (record.output_tokens_actual - 1)` directly from `decode_ms` rather than copying `ServerTiming.tpot_ms`.
   - **Absent `mean_itl_ms`**: When `"mean_itl_ms"` is omitted or `None` in `raw`, `parse_vllm_metrics()` (`telemetry.py:180`) sets `tpot_ms=None` and `qualify_server_timing()` returns `QUALIFIED_SERVER` (verified by `tests/test_telemetry.py:15–19, 183–209` and `test_gap6b_contract_tpot_is_optional_when_absent_or_single_token`).
3. **Contract Decision Needed Only for Explicit Invalid `mean_itl_ms` Values (e.g., `-5.0`, `NaN`, `bool`)**:
   - In `src/paper1/telemetry.py:30–37, 191–197`, `qualify_server_timing()` includes `"tpot_ms"` in `_TIMING_FIELDS` and rejects any `ServerTiming` whose `tpot_ms` is non-`None` and invalid as `UNQUALIFIED_SERVER`. However, `parse_vllm_metrics()` (`line 180`) pre-filters `raw.get("mean_itl_ms")` through `_valid_duration()`, erasing negative/NaN/boolean `mean_itl_ms` to `None` before `qualify_server_timing()` runs.
   - **Policy Option 6B-1 (Strict Corrupted-Telemetry Rejection — tested in `test_gap6b_strict_policy_parse_vllm_metrics_must_not_qualify_explicit_negative_mean_itl_ms`)**: If `raw.get("mean_itl_ms") is not None and _valid_duration(raw.get("mean_itl_ms")) is None`, set `provisional_qualification = MetricQualification.UNQUALIFIED_SERVER` (while keeping absent/`None` `mean_itl_ms` fully eligible for `QUALIFIED_SERVER`).
   - **Policy Option 6B-2 (Core-Only Qualification)**: Retain `QUALIFIED_SERVER` whenever the 5 mandatory core fields and `n == 1` are valid, treating `_valid_duration(raw.get("mean_itl_ms")) -> None` as intentional sanitization of an unused optional field.

---

### 7.3 End-to-End Reachability Proof for Gaps 3–5 (Why They Are Not Elevated to Production Bugs)

| Gap | Upstream / Downstream Guard in `12a273c` | End-to-End Reachability Proof | Final Classification |
| :--- | :--- | :--- | :--- |
| **Gap 3A** (`nvidia_runtime.py:4148–4152`) | `NvidiaRuntime._build_stream_dispatcher()` (`lines 6632, 6745`) and `execute_run()` (`lines 7484–7492`) always populate the `"finish_reason"` key (`str` or `None`) in `obs_entry`. | The `else: finish_reason = "length"` branch at `line 4152` executes only when `"finish_reason" not in obs`, which is **unreachable** on the live runtime path. | **Single-Validator Limitation (Guarded Upstream)** |
| **Gap 3B** (`nvidia_runtime.py:7430–7442`, `vllm_admission.py:3702–3708, 3865–3878`) | `OpenAIStreamingBackend._create_stream()` (`openai_stream.py:423–427`) sets `"ignore_eos": True, "min_tokens": M, "max_tokens": M` for `FIXED_LENGTH`; `generate()` (`316–318`), `execute_run()` (`7440`), and `join_state()` (`3872`) require `output_tokens_actual == M`; `validate_admission_trace()` (`3692`) requires non-empty `term_ev.terminal_reason`. | Reaching `join_state()` with `fixed_length_achieved=True` and `finish_reason=None` requires an SSE stream to omit `choice.finish_reason` while still delivering the exact $N=M$ final usage chunk and an engine `COMPLETED` event. | **Contract Ambiguity / Single-Validator Limitation** |
| **Gap 4** (`evaluate.py:1229–1231, 1397–1399, 4081–4085, 5550–5552`) | Upstream `vllm_admission.py:3734, 3759–3784`, `telemetry.py:172–173, 210–223`, `latency.py:120–141`, and `nvidia_calibration.py:1025–1031` construct and verify $T = W + S$. | No record produced by the live runtime/telemetry pipeline can violate $T = W + S$. Bypass occurs **only** if a caller passes manually mutated JSON/dict bundles directly into `evaluate_final()` or `evaluate_selection_adequacy()`. | **Single-Validator Limitation (Guarded Upstream)** |
| **Gap 5** (`openai_stream.py:222` vs `vllm_admission.py:2161, 3160–3184`) | `_resolve_explicit_client_clock_domain_id()` (`nvidia_commands.py:581–586`) and `build_request_rows_from_observations()` (`nvidia_runtime.py:4058–4089`) default `client_clock_domain_id` to `None`, so `same_client_engine_clock_domain` is `False` by default. | Cross-clock comparison is dormant unless a caller explicitly configures `client_clock_domain_id` equal to engine `clock_domain_id`. All server queueing/service durations ($W, S, T$) are computed strictly within the engine `monotonic_ns` domain. | **Contract Ambiguity / Single-Validator Limitation** |

---

### 7.4 Phase 1 Pytest Regression Test Matrix & Python 3.12 Execution Record

All reproducers and contract checks are implemented in **`research/paper1-stochastic-service-queueing/tests/analysis/test_measurement_integrity_reproducers.py`**. Commands, run from `research/paper1-stochastic-service-queueing/` with `.venv` Python `3.12.14` (`pytest-9.1.1`):

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) \
  tests/analysis/test_measurement_integrity_reproducers.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider -rfEX --basetemp=/private/tmp/p1-pytest-$(date +%s) tests/
.venv/bin/ruff check tests/analysis/test_measurement_integrity_reproducers.py tests/test_nvidia_remediation_audit.py
.venv/bin/ruff format --check tests/analysis/test_measurement_integrity_reproducers.py
```

**Execution record (2026-11-09, macOS host, branch `audit/paper1-gap-reconciliation-12a273c`):**

| Scope | Result |
| :--- | :--- |
| `tests/analysis/test_measurement_integrity_reproducers.py` | **8 passed, 8 xfailed, 0 failed** |
| T12 audit (`test_t12_complete_test_collection_and_legacy_mac_mlx_suite_integrity`, `test_t12_r01_to_r21_counterexample_registry_and_ast_presence`, new `test_t12_strict_xfail_allowlist_accepts_only_the_fully_specified_strict_form`) | **3 passed** |
| Full `tests/` (2,407 collected, 24 min 05 s) | **1,828 passed, 8 xfailed, 71 failed, 500 errors, 0 XPASS** |
| `ruff check` (both files) / `ruff format --check` (reproducers) | clean / clean |

The full suite is **not green on this host**, for reasons outside this change:

- **570 of the 571 failures/errors are environmental.** The legacy Mac/MLX engine suites (`test_engine_event_*`, `test_engine_overhead_*`, `test_mlx_instrumented_timing_export.py`) need `.venv-mlx/` (pinned `mlx_lm` source; 511 `FileNotFoundError` plus 41 "pinned installed source is unavailable") and the git-ignored `data/interim/mei-overhead-prepared--seed11-v1/` (16 `FileNotFoundError` plus 2 "missing or unsafe source artifact"). Neither exists on this host. Recreating them may require model or tokenizer downloads (guardrail 1), so this was not attempted. These failures are classified as pre-existing by inspection: the missing paths are untouched by this change. They were not re-run at `07cc459`.
- **1 timing flake:** `tests/test_vllm_admission.py::test_t3_close_enforces_shared_deadline_across_write_flush_fsync_close_and_receipt[unlink_and_abort_marker]` exceeded its 0.08 s wall-clock budget (0.213 s) under full-suite load. It passed in the first full run and in 5 of 5 isolated re-runs (55 of 55 parametrizations).
- The earlier full run, before the T12 allowlist, had the same 570 environmental failures/errors plus 1 T12 failure caused by the new xfail markers. That failure is resolved by the allowlist.

All eight reproducers in Part I are marked `@pytest.mark.xfail(strict=True, raises=AssertionError, reason=...)`. Consequences: (a) while the defect or the undecided contract persists, the test is reported as **XFAIL** instead of FAILED; (b) `raises=AssertionError` prevents an unrelated crash (import error, `TypeError`, fixture breakage) from being silently counted as an expected failure; (c) once production code satisfies the asserted contract, the test becomes **XPASS(strict)** and fails the suite, so the marker must be removed in the same commit as the authorized fix. Expected values were not changed. The "Assertion failure observed" column below is the assertion message pytest records for each XFAIL on unpatched `12a273c`.

The T12 release audit (`tests/test_nvidia_remediation_audit.py`) forbids skip/xfail decorators throughout `tests/`. As an approved, narrow exception, it allowlists only this file and only the exact `strict=True, raises=AssertionError, reason=<literal>` form on test functions (decision record `docs/decisions/2026-11-09-t12-strict-xfail-allowlist-measurement-integrity.md`). skip and class- or module-level xfail stay forbidden, and so does any skip/xfail on the R01–R21 registry tests.

Part I is split by governance category (Section 7.5):

#### 7.4.1 Part I-A — Confirmed Bugs (`TestConfirmedBugs`, Category A, 4 XFAIL strict)

> **Update 2026-11-09 (step 3, Category A fixes authorized by the researcher):** all four tests now **PASS** and their xfail markers are removed. Fixes:
> - 2A: phase filter in `select_s0_training_rows()`.
> - 2B: `1 ≤ N ≤ M` for `NATURAL_EOS` in `select_s0_training_rows()`.
> - 6A: all five core server fields required for `QUALIFIED_SERVER` in `validate_request_timing()`.
> - 8A: warmup-before-measurement tie order in `simulate_scenario_state()`.
>
> The 6A test's last assertion was corrected with researcher approval. It used to build `E0Config()` without its required arguments and expect a `ValueError`; it now checks that `e0._validate_rows()` returns a `"server"` reason. The "Outcome" column below records the pre-fix baseline.

| Test Function | Priority & Gap | Asserted Contract | Assertion Failure Observed on Unpatched `12a273c` | Outcome |
| :--- | :---: | :--- | :--- | :---: |
| `test_gap2a_select_s0_training_rows_must_reject_warmup_phase_rows` | **P0 — Gap 2A** | `select_s0_training_rows()` must reject `phase="WARMUP"` rows (`"warm-1" not in eligible_ids`). | `"warm-1"` is admitted into `elig.eligible_rows` (`['warm-1', 'meas-over-cap', 'meas-zero']`). | **XFAIL** |
| `test_gap2b_select_s0_training_rows_and_fit_s0_must_reject_n_zero_and_n_gt_m_in_natural_eos` | **P0 — Gap 2B** | `select_s0_training_rows()` must reject $N=0$ and $N=100 > M=32$ in `NATURAL_EOS` (`eligible_ids == []`) and `fit_s0()` must return `status == "UNSUPPORTED"`. | `assert ['meas-over-cap', 'meas-zero'] == []` (first assertion). Called directly on the same fixture, `fit_s0()` returns `status == "FROZEN_S0"`, not `"UNSUPPORTED"` (the earlier version of this table said `"OK"`, which was inaccurate). | **XFAIL** |
| `test_gap6a_validate_request_timing_must_reject_qualified_server_with_none_submetrics` | **P0 — Gap 6A** | `validate_request_timing()` must return errors (`errors != []`) for `QUALIFIED_SERVER` rows with all-4-`None` or partial-`None` (`server_decode_ms=None`) sub-metrics; `e0._validate_rows()` must raise. | `assert [] != []`: `validate_request_timing()` returns no errors for the all-`None` row (first assertion; later assertions are not reached). | **XFAIL** |
| `test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario` | **P1 — Gap 8A** | On a campaign-valid `POISSON_RHO` `QueueScenario` built via `build_queue_scenario()` at $K=1$, `Q1-serial` and `Q1-state` must agree. | `assert 0.0 == 5.0 ± 1.0e-12` (`pred_state.mean_wait_s == 0.0` vs `pred_serial.mean_wait_s == 5.0`). | **XFAIL** |

#### 7.4.2 Part I-B — Pending Methodology Decision (`TestPendingMethodologyDecision`, Category B, 4 XFAIL strict)

> **Update 2026-11-11 (Gap 7 and Gap 8B signed and implemented; Gap 1 / 6B still pending):**
> - **Gap 7A / 7B → option 7-1** (`docs/decisions/2026-11-11-paper1-gap7-deadline-boundary-amendment.md`): one inclusive, exact rule everywhere (`t <= d`; interval PASS iff `L >= -τ and U <= τ`). The `+ 1e-12` at `evaluate.py:4118` and `:5581` was removed. `test_gap7a_*` now **passes** with its xfail marker removed; `test_gap7b_*` was **rewritten** (authorized by the record §4.5) to `test_gap7b_classify_interval_straddle_by_ieee754_rounding_is_inconclusive`, asserting `INCONCLUSIVE` / `STRADDLES_THRESHOLD` for `upper = 0.1 + 0.2` and `PASS` for an exact `upper = 0.3`.
> - **Gap 8B → option 8B-1** (`docs/decisions/2026-11-11-paper1-gap8b-measurement-origin-amendment.md`): the measurement origin is the drained empty state verified by the run's drain evidence. `QueueScenario` carries `initial_condition_evidence` / `drain_evidence_sha256` (set by `build_queue_scenario` from `bundle["drain_evidence"]`, or from the run-level `drain_evidence` replicated on SELECTION records); `initial_condition_support()` gates `evaluate_final` (Q0, Q1-serial, Q1-state) and `evaluate_selection_adequacy` with the new status `UNSUPPORTED_INITIAL_CONDITION`; `QueuePolicy` rejects `FROZEN_WARMUP_PREFIX_MIN` with `FROZEN_CONCRETE_SCHEDULE`; the diagnostic prefix variant anchors `meas_origin_s` at the last simulated warm-up departure in both simulators. New tests: `TestGap8bEmptyStartInitialCondition` (6 tests, written RED before the change). The Gap 8A fixture now uses `FINITE_WINDOW_EMPTY_START` with verified drain evidence, because the previous combination is rejected by the signed policy rule.
> - **Gap 1 → Option 1-A and Gap 6B → 6B-2, implemented 2026-11-11** (open values fixed the same day, record §4a): `length_model.py` now has completed-request support `N ∈ {1..M}`, a step-indexed hazard (`n ≥ 1`), no `log1p(cap_m)` feature (`3 + |task classes|` non-intercept dims), no post-hoc renormalisation in `pmf()`, and rejects `N = 0` / `N > M` TRAIN rows; `service_model.py` checks the new payload dimension. `test_gap1_*` passes with its xfail removed and the wrong `mix_probs[0]` assertion replaced per record §1.7. 6B-2: `telemetry.py` unchanged; `test_gap6b_*` rewritten to the signed contract (`QUALIFIED_SERVER`, `tpot_ms = None`); the offline anomaly count `paper1.nvidia_evidence.count_raw_itl_anomalies` reads `bundle.json` only after its digest matches the ledger (`tests/test_gap6b_raw_itl_anomaly_count.py`). New unit tests in `tests/analysis/test_length_model.py` (zero mass at `N = 0`, cap as pure truncation point, rejection) were written RED first. No test in `TestPendingMethodologyDecision` is xfail any more; the "Outcome" column records the pre-fix baseline.

These are **not** confirmed bugs. Each test encodes one candidate contract; none may drive a code change before the researcher signs off the corresponding decision. If a different option is chosen, the expectation is rewritten as part of that approved amendment (never to make the test pass).

| Test Function | Gap | Contract Encoded by the Test (Pending Decision) | Assertion Failure Observed on Unpatched `12a273c` | Outcome |
| :--- | :---: | :--- | :--- | :---: |
| `test_gap1_length_model_pmf_and_online_mixture_must_assign_zero_mass_to_n_equals_zero` | **Gap 1** (§7.1) | Completed-request support $N \in \{1, \dots, M\}$: `pmf(lm, x, z, 8)[0] == 0.0` and `online_mixture_components(...)[1][0] == 0.0`. This expectation is common to Options 1-A and 1-B; the choice between them is the pending decision. | `assert 0.027391153622097743 == 0.0` (2.74% mass assigned to $N=0$). | **XFAIL** |
| `test_gap6b_strict_policy_parse_vllm_metrics_must_not_qualify_explicit_negative_mean_itl_ms` | **Gap 6B** (§7.2) | **Encodes Option 6B-1** (strict rejection): explicit `mean_itl_ms: -5.0` must yield `UNQUALIFIED_SERVER`. Under Option 6B-2 (core-only qualification) this expectation is wrong. | `timing.qualification` is `MetricQualification.QUALIFIED_SERVER` (`tpot_ms` coerced to `None`). | **XFAIL** |
| `test_gap7a_evaluate_final_and_selection_adequacy_must_agree_on_ieee754_deadline_boundary` | **Gap 7A** | `evaluate_final()` (strict `t_val <= d_v`, `evaluate.py:1525`) and `evaluate_selection_adequacy()` (`t_val <= d_v + 1e-12`, `evaluate.py:4118`) must agree on `w=0.1, s=0.2, d=0.3`. Requires agreement only; does not prescribe which rule. | `assert 0.0 == 1.0 ± 1.0e-12` (`evaluate_final` `0.0` vs `evaluate_selection_adequacy` `1.0`). | **XFAIL** |
| `test_gap7b_classify_interval_must_not_straddle_on_ieee754_boundary_sum` | **Gap 7B** | **Encodes a boundary rule with floating-point tolerance**: `classify_interval()` on `upper = 0.1 + 0.2` against `upper_bound = 0.3` must return `"PASS"`. Under a strict no-tolerance rule this expectation is wrong. | `assert 'INCONCLUSIVE' == 'PASS'` (`STRADDLES_THRESHOLD` because `0.30000000000000004 > 0.3`). | **XFAIL** |

#### 7.4.3 Part II — Passing Upstream Guard, Reachability & Filtration Tests (`TestPassingUpstreamGuardsAndContractBehavior`, 8 Passed)

| Test Function | Scope | Verified Invariant on `12a273c` | Result |
| :--- | :---: | :--- | :---: |
| `test_gap1_upstream_records_and_token_validator_contract_boundaries` | Gap 1B | `RequestRecord` rejects $N > M$; `validate_output_token_count` enforces `cap >= 1` vs `N >= 0`. | **PASSED** |
| `test_gap2_select_s0_training_rows_blocks_final_split_and_admits_valid_rows` | Gap 2 | `select_s0_training_rows()` raises `FinalSplitLeakageError` on `FINAL` split rows and admits valid `TRAIN` + `MEASUREMENT` rows (`FIXED_LENGTH` $N=M$ and `NATURAL_EOS` $1 \le N \le M$). | **PASSED** |
| `test_gap3_reachability_explicit_non_length_finish_reason_is_rejected_while_none_passes` | Gap 3 | Explicit `finish_reason="stop"` in `FIXED_LENGTH` is rejected (`FIXED_LENGTH_EARLY_STOP`); `None` passes when $N=M$. | **PASSED** |
| `test_gap4_reachability_upstream_validators_reject_t_ne_w_plus_s_while_evaluate_trusts_bundle` | Gap 4 | Upstream `qualify_server_timing` and `validate_request_timing` reject $T \ne W + S$; direct `evaluate_final` bundle injection trusts `total_s`. | **PASSED** |
| `test_gap5_reachability_clock_domain_is_dormant_by_default_and_active_only_when_explicit` | Gap 5 | `_resolve_explicit_client_clock_domain_id` defaults to `None`; `INVALID_TIMESTAMP_ORDER` fires only when explicitly set to `"dom-1"`. | **PASSED** |
| `test_gap6b_contract_tpot_is_optional_when_absent_or_single_token` | Gap 6B | Absent or `None` `mean_itl_ms` is `QUALIFIED_SERVER`; direct `qualify_server_timing` rejects non-`None` `tpot_ms=-5.0`; `apply_server_metrics` sets `server_tpot_ms=None` for $N=1$ and `decode_ms/(N-1)` for $N>1$. | **PASSED** |
| `test_gap8c_build_queue_scenario_rejects_warmup_rows_in_bundle_records` | Gap 8C | `build_queue_scenario` accepts `WARMUP` in `planned_schedule` (`POISSON_RHO`) and rejects `WARMUP` in `bundle["records"]`. | **PASSED** |
| `test_filtration_separation_q1_is_invariant_to_measured_holdout_admission_and_outcomes` | Filtration $\mathcal{I}_{\text{Q1}}$ vs. $\mathcal{I}_{\text{adm},i}$ | Two-way non-inclusion ($\mathcal{I}_{\text{adm},i} \not\subset \mathcal{I}_{\text{Q1}}$ and $\mathcal{I}_{\text{Q1}} \not\subset \mathcal{I}_{\text{adm},i}$): mutating holdout `c_adm, q_adm, arrival_s, wait_s, service_s, total_s, output_tokens` changes `S1-online` (`online_service_moments`) while leaving `QueueScenario`, `Q1-serial`, and `Q1-state` (with fitted `ServiceModel`/`LengthModel`) bit-for-bit identical. | **PASSED** |

---

### 7.5 Impact Assessment & Partition: Pure Code Fixes vs. Methodology Amendments

Before authorizing any production code changes or re-signing frozen artifacts, the 8 gaps partition cleanly into two governance categories:

1. **Category A — Pure Defensive / Bug-Fix Changes (Zero Change to Mathematical Estimators on Valid Data)**:
   - **Gap 2A & 2B (`analysis/main/service_model.py:2303–2362`)**: Enforce `row.get("phase", "MEASUREMENT") == "MEASUREMENT"` and `1 <= int(n_raw) <= int(m_raw)` in `select_s0_training_rows()`. On clean campaign data (where warmup rows are separated and `NvidiaRuntime` already enforces $1 \le N \le M$), fitted $S_0$ parameters do not change, while contaminated inputs are deterministically blocked.
   - **Gap 6A (`src/paper1/latency.py:120–141`)**: Require all five core server timing fields (`server_total_ms`, `server_queue_ms`, `server_service_ms`, `server_ttft_after_schedule_ms`, `server_decode_ms`) to be non-`None` when `metric_qualification is MetricQualification.QUALIFIED_SERVER`.
   - **Gap 6B (if Option 6B-1 is chosen, `src/paper1/telemetry.py:165–170`)**: Mark `provisional_qualification = MetricQualification.UNQUALIFIED_SERVER` when `"mean_itl_ms" in raw and raw["mean_itl_ms"] is not None and _valid_duration(raw["mean_itl_ms"]) is None`, while keeping absent/`None` `mean_itl_ms` optional.
   - **Gap 8A (`analysis/main/queue_models.py:399–401, 712–724`)**: Preserve warmup-before-measurement phase ordering when `simulate_scenario_state()` combines warmup and measurement attempts at `meas_origin_s` so that `Q1-state` and `Q1-serial` agree identically at $K=1$.
   - **Gaps 3B, 4, 5 (Optional Defensive Hardening)**: Require `row.finish_reason == "length"` for `FIXED_LENGTH` completion in `vllm_admission.py`, add `abs(t_obs - (w_obs + s_obs)) <= 1e-6` check in `evaluate.py`, and use `time.monotonic_ns()` in `openai_stream.py:222`.
2. **Category B — Methodology-Affecting Changes (Require Explicit Methodology Amendment & Re-Freeze Decision)**:
   - **Gap 1 — decided 2026-11-09 (Option 1-A), values fixed and implemented 2026-11-11 (see §7.4.2 update)** (`analysis/main/length_model.py:167–173, 252–271`, `analysis/main/service_model.py:1126–1133`): Restricting discrete hazard steps to $n \in \{1, \dots, M-1\}$ (Option 1-A) or $n \in \{1, \dots, M\}$ with `finish_reason` censoring indicator $\delta_i$ (Option 1-B) changes `LengthModel` weights, `feature_means`/`feature_stds`, online service mixture weights (`online_mixture_components`, `online_cdf`, `sample_online_service`), and `ModelManifest` SHA-256 digests (`compute_analysis_source_digests()`).
   - **Gap 7A & 7B — decided 2026-11-11 (option 7-1, implemented; see §7.4.2 update)** (`analysis/main/evaluate.py:1525, 1640, 2694, 4118, 5581`, `analysis/main/queue_models.py:589, 776`, `analysis/main/uncertainty.py:936`)**: Unifying the deadline boundary rule (either strict `t <= d` everywhere or `t <= d + 1e-12` everywhere) and interval boundary tolerance modifies `analysis/main/` source digests enforced by `_verify_live_source_inventory()` (`service_model.py:3201`) and can alter boundary adequacy classifications.
   - **Gap 8B — decided 2026-11-11 (option 8B-1, implemented; see §7.4.2 update)** (`analysis/main/queue_models.py:545–572, 712–724`): Changing whether `meas_origin_s` is anchored to the planned warmup schedule window `max(warm_attempts[-1].planned_offset_s, warmup_min_s)` vs. random warmup completion time changes the queueing initial condition definition (`FROZEN_WARMUP_PREFIX_MIN`).

