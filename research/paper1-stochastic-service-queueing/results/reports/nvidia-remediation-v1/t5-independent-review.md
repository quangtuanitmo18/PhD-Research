# Task T5 Independent Review — Connect Real Runtime with Qualification, Calibration, and Capture (`R01–R04`, `R08–R11`)

- **Date:** 2026-10-20
- **Reviewer Conversation ID:** `a18b20e8-10ec-49f6-ba57-b66dc35d3db0`
- **Scope:** Task `T5` (`docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`, lines 169–184)
- **Target Files:**
  - `src/paper1/backends/openai_stream.py`
  - `src/paper1/nvidia_qualification.py`
  - `src/paper1/nvidia_calibration.py`
  - `src/paper1/nvidia_runtime.py`
  - `src/paper1/nvidia_campaign.py`
  - `src/paper1/nvidia_commands.py`
  - `tests/backends/test_openai_stream.py`
  - `tests/test_nvidia_qualification.py`
  - `tests/test_nvidia_calibration.py`
  - `tests/test_nvidia_runtime.py`
  - `tests/test_nvidia_campaign.py`
- **Reference Authorities:**
  - `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`
  - `docs/specs/2026-10-13-paper1-nvidia-rental-runbook.md`
  - `docs/decisions/2026-10-16-nvidia-remediation-baseline.md`
- **Current disposition (2026-10-23):** **ACCEPTED_OFFLINE**. Final scoped review and direct test evidence: [t5-final-acceptance-2026-10-23.md](t5-final-acceptance-2026-10-23.md). G0 remains SAFE_BLOCKED; no GPU qualification or rental readiness is asserted. Earlier review rounds/counts below are retained as historical records, not a new combined test result.

---

## 1. Spec & Remediation Requirements Cross-Check (`T5`)

| Requirement | Implementation Reference | Verification Summary | Status |
|---|---|---|---|
| **R1. Local fake HTTP/SSE + fake process/GPU integration for CLI commands (`qualify`, `estimate`, `freeze`, `collect`) without production fake-pass flags** | `src/paper1/nvidia_commands.py`, `src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py` | CLI commands invoke `NvidiaRuntime` and `CampaignRunner` end-to-end: request dispatch over HTTP/SSE (`/v1/chat/completions`, `/metrics`, `/health`), response/usage parsing, raw artifact persistence, disk-backed Condition C `AdmissionEvent` JSONL trace validation/state join via `VllmAdmissionCollector.read_jsonl_events`, and report derivation. Zero non-existent `/v1/paper1/...` endpoints exist. | PASS |
| **R2. Workload dispatch modes (`E1` sequential, `E2` closed-loop, `E3/E4/E5` scheduled open-loop) without hidden semaphore or coordinated omission** | `src/paper1/nvidia_runtime.py`, `src/paper1/backends/openai_stream.py` | Enforces `ignore_eos=True` and `min_tokens=M` for `FIXED_LENGTH` (`N == M`) and natural stop for `NATURAL_EOS` (`1 <= N <= M`), `stream_options={"include_usage": True}`, `X-Request-Id` header propagation, and complete accounting of `COMPLETED`, `TIMED_OUT`, `CANCELLED`, `HTTP_ERROR`, `CONNECTION_ERROR`, and `UNSENT` requests (including draining all already-sent in-flight requests when the 512 safety cap stops further dispatch). | PASS |
| **R3. Strict qualification contract (`{main7b, external3b}`, exact regimes/blocks/order, `3024` attempts/model, B/C source parity, C API parity)** | `src/paper1/nvidia_qualification.py`, `src/paper1/nvidia_commands.py` | Rejects missing/unknown/duplicate `(model_id, regime_id, block_index, condition)` blocks, non-finite latency/makespan metrics, `NATURAL_EOS` or non-paired achieved fixed-length (`output_tokens_actual == output_tokens_max`, `finish_reason == "length"`) across Conditions A/B/C, B/C source tree digest mismatch, non-zero Condition B collector events, and Condition C collector/API parity failures. Production `qualify` executes `burst4` ($C=4$) and `burst32` ($C=32$) concurrency waves with `max_workers=32` and `/metrics` drain verification between waves. | PASS |
| **R4. Stage-scoped `qualify`, `estimate`, `freeze`, and `collect` with `BudgetWatchdog` and evidence chain verification** | `src/paper1/nvidia_commands.py`, `src/paper1/nvidia_calibration.py`, `src/paper1/nvidia_campaign.py` | `qualify` executes runtime probes and derives `QualificationReport`; `estimate` runs bounded `CAP-CAL` (`measure_closed_loop_r0`, `run_poisson_probe` with real timed open-loop request dispatch and background `/metrics` polling) + `DEADLINE-CAL` (enforcing `stage == "DEADLINE-CAL"`, `model_id`, `seed == 101`, `attempted_requests == 1100`, `completed_requests >= 1000`, and `len(engine_total_ms) == completed_requests` across `PilotRunEvidence` and `Mapping` inputs per Runbook §9) over `/v1/chat/completions` SSE and `estimate_campaign_eta_from_probes` and loads `skeletons` from disk/config; `freeze` verifies upstream digests and approvals; `collect` dispatches the full attempted schedule via `CampaignRunner`. | PASS |
| **R5. Live 1 Hz GPU/host telemetry capture, secret redaction, and mid-campaign fingerprint drift abort** | `src/paper1/nvidia_qualification.py`, `src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py` | Captures 1 Hz GPU/host telemetry alongside raw SSE chunks and monotonic timestamps; `sanitize_log_text` redacts `Bearer` tokens, `OPENAI_API_KEY`, `HF_TOKEN`, generic API keys, and URL basic-auth credentials (`user:pass@host`) with `[REDACTED_SECRET]`; source/model/image fingerprint drift aborts the campaign immediately. `client_clock_domain_id` is recorded strictly from verified measurement evidence (`_resolve_explicit_client_clock_domain_id`) and never auto-populated from the engine's `clock_domain_id`. | PASS |
| **R6. Windowed warm-up convergence, drain verification, and E4 phase-0 reset (`0.6 * lambda_cap`)** | `src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py` | `run_warmup` and `verify_warmup_result` enforce rate pacing and deadline bounding on both real (`time.monotonic`) and fake clocks (`requests == 200 <= 440`, `elapsed_s <= 1800s`, `min_paced_s <= max_elapsed_s`, `elapsed_s >= 0.8 * ((completed - 1) / rate_rps)`, service latency drift `<= 5%`, throughput drift `<= 5%`), align rate/concurrency fields with `plan_cell_warmup`, bound `generate()`/`future.result()` by remaining warm-up deadline, and require post-warmup drain (`running == 0`, `waiting == 0`) before measurement. | PASS |
| **R7. Local mock canary & resume safety (`PARTIAL` on insufficient completions, no replay of started cells)** | `src/paper1/nvidia_campaign.py`, `tests/test_nvidia_campaign.py`, `tests/test_nvidia_runtime.py` | Exercises `main7b`/`external3b`, `FIXED_LENGTH`/`NATURAL_EOS`, queueing/cancellation/preemption, transient failures, `PARTIAL` marking when completions fall below the minimum threshold, and resume without replaying already-started cells. | PASS |

---

## 2. Review Findings Closed Before Approval

### Round 1 Findings
1. **URL Basic-Auth Credential Redaction (`src/paper1/nvidia_qualification.py`, `tests/test_nvidia_qualification.py`):**
   - Added URL userinfo password redaction pattern (`r"(?i)\b[a-z][a-z0-9+.-]*://[^/\s:@]+:(?!\[REDACTED_SECRET\])[^/\s@]+@"`) to `_SECRET_PATTERNS` so `https://user:pass123@example.com/v1/models` is sanitized to `https://user:[REDACTED_SECRET]@example.com/v1/models`.
   - Fixed `_convert_probe_measurement` to use `_tree_digest` and valid `ConditionBlockMeasurement` fields without importing a non-existent symbol from `paper1.vllm_admission`.
2. **Dual-Signature Campaign ETA Estimator & `PilotRunEvidence` Defaults (`src/paper1/nvidia_calibration.py`):**
   - Extended `estimate_campaign_eta_from_probes` to support both direct model-level arguments (`probe_rates_rps`, `total_requests_by_model`, `fixed_overhead_seconds`, `max_seconds`, `max_usd`) and cell-level arguments (`cell_probe_rps`, `attempt_budgets`, `open_loop_last_offsets_s`), returning both `"fixed_seconds"` and `"fixed_overhead_s"` as well as `"within_budget"`.
   - Added default values on `PilotRunEvidence` (`stage="CAP-CAL"`, `model_id="main7b"`, `requests=()`).
3. **`BudgetWatchdog` CLI Wiring (`src/paper1/nvidia_commands.py`):**
   - Fixed `BudgetWatchdog` initialization in `_run_qualify_cmd` and `_run_estimate_cmd` to pass `campaign_id`, `campaign_dir`, `authorization_sha256`, and `hourly_rate_usd=float(auth.get("hourly_rate_usd", 1.99))`.
4. **Warm-up Convergence Error Messages & Window Scaling (`src/paper1/nvidia_runtime.py`, `tests/test_nvidia_runtime.py`):**
   - Aligned `verify_warmup_result` error strings (`"exceeds max 440"`, `"exceeds max 1800s"`, `"service latency drift"`, `"rps / throughput drift"`) and scaled baseline warm-up window metrics in `test_nvidia_runtime.py` so both latency and throughput drift exceed the `5%` (`0.05`) Runbook §7 threshold when testing drift rejection.
5. **Ruff Cleanliness Across All T5 Files:**
   - Resolved all 16 Ruff diagnostics (`TRY004`, `SIM102`, `SIM114`, `B009`, `C409`, `F821`).

### Round 2 Adversarial Review Findings
1. **Failure Path `ImportError` in `run_live_qualification_probes` (`src/paper1/nvidia_qualification.py:1458`):**
   - Removed the broken `from paper1.nvidia_evidence import compute_qualification_digest` import on the failure path when `extra_reasons` is non-empty, returning `QualificationReport(status="FAILED", main_allowed=False, evidence_sha256="")` directly (matching `run_qualification`).
2. **`RequestRow` Construction Bug in `_convert_probe_measurement` (`src/paper1/nvidia_qualification.py:1310-1370`):**
   - Fixed `_convert_probe_measurement` when `probe.condition == "C"` and `probe.admission_config is not None` to construct `RequestRow` with `generation_mode: GenerationMode` and `request_status: RequestStatus` and without the invalid `input_tokens` keyword argument.
3. **`c_collector_events` Round-Trip Deserialization Mismatch in `_convert_probe_measurement` (`src/paper1/nvidia_qualification.py:1274`):**
   - Changed `c_events` to `0 if (probe.condition == "C" and len(events) == 0) else None` so `qualification_report_from_dict(qualification_report_to_dict(live_rep)) == live_rep` holds for reports produced by `run_live_qualification_probes`.
4. **Authorization `operator_cost_approved` and `hourly_rate_usd` Stripping in `_require_valid_manifest_authorization` (`src/paper1/nvidia_commands.py:161-182`):**
   - Enforced `operator_cost_approved is True` when present in authorization JSON payloads (failing closed on `False`) and preserved validated `hourly_rate_usd` values onto the returned authorization dictionary.
5. **Persisting Joined `QualifiedRequest` Rows in `NvidiaRuntime.execute_run` (`src/paper1/nvidia_runtime.py:4341-4366`):**
   - Serialized `joined = join_state(req_rows, validated_trace)` into `result_dict["request_rows"]` (along with `result_dict["admission_errors"]`) so `CampaignRunner._commit_run_bundle` persists the joined `QualifiedRequest` rows into per-run `observations.json`.

### Round 3 Package 5C Remediation & Independent Verification Findings (`runtime_hooks=None` Production Path)
1. **Eliminated Non-Existent `/v1/paper1/...` HTTP Endpoints (`src/paper1/nvidia_commands.py`):**
   - Removed `_fetch_json_endpoint`, `_parse_admission_events_and_config`, and all `/v1/paper1/qualify/...`, `/v1/paper1/estimate/...`, and `/v1/paper1/skeletons` HTTP endpoints.
   - Rewrote `_build_production_qualify_probes` and `_build_production_estimate_probes` so `e0_probe_runner`, `overhead_probe_runner`, `state_probe_runner`, `measure_closed_loop_r0`, `run_poisson_probe`, and `deadline_calibration_runner` drive `/v1/chat/completions` SSE directly via `OpenAIStreamingBackend`, verify server drain and queue depth via `/metrics` (`_fetch_prometheus_metrics`), and read Condition B/C `AdmissionEvent` JSONL traces from disk via `VllmAdmissionCollector.read_jsonl_events`.
   - Loaded `skeletons` in `_run_estimate_cmd` from `rt_cfg.get("skeletons")`, `rt_cfg.get("skeletons_path")`, or `<campaign_dir>/manifest/skeletons.json` (failing closed with exit code `2` if missing).
2. **Removed Fabricated Telemetry & Hardcoded Dispatch Lag in `run_poisson_probe` (`src/paper1/nvidia_commands.py:1180-1315`):**
   - Replaced the synthetic in-memory telemetry loop (`effective_cap_rps = 1.25 * r0_ref; drift_rate = max(0.0, rate_rps - effective_cap_rps)`) and hardcoded `"send_start_s": sched_s + 0.0005` with real timed open-loop request dispatch (`actual_send_s = max(0.0, time.perf_counter() - probe_start_s)`) and a background thread polling `_fetch_prometheus_metrics(self._base_url)`.
3. **Eliminated `client_clock_domain_id` Spoofing (`src/paper1/nvidia_commands.py:293-298, 729, 1072, 2097-2100`):**
   - Added `_resolve_explicit_client_clock_domain_id(runtime_cfg)` and removed all fallbacks that defaulted `client_clock_domain_id` from engine `clock_domain_id` or `"mono-node-01"`.
4. **Condition B Zero-Events Verification, Condition URL Resolution, and Live `IN_PROGRESS` Collector Receipt Handling (`src/paper1/nvidia_commands.py:253-290, 525-545, 663-715`):**
   - Added `_read_condition_b_events_from_disk` so Condition B checks any configured Condition B admission log path and fails closed if `b_collector_events != 0`.
   - Extended `_resolve_model_base_url` to accept `(runtime_cfg, model_id, condition)` and support `condition_switch_hook` / `server_switcher` and `condition_urls`.
   - Fixed `_read_admission_events_from_disk` so a live `VllmAdmissionCollector` whose `.receipt.json` sidecar is in its initial `flush_status == "IN_PROGRESS"` state is read with `allow_incomplete=True`, whereas finalized or unhealthy receipts (`COMPLETE`, `OVERFLOW`, `WRITE_ERROR`, `TIMEOUT`) enforce `allow_incomplete=False` and full SHA-256 verification.
5. **Production `admission_collector` Wiring & Fail-Closed Admission Trace Validation (`src/paper1/nvidia_commands.py`, `src/paper1/nvidia_runtime.py`):**
   - Wired a production disk-backed `admission_collector(run_id)` in `_run_collect_cmd` when `runtime_hooks.get("admission_collector")` is `None` in production `stream_backend` mode.
   - Updated `NvidiaRuntime.execute_run` to fail closed with `result_dict["status"] = "FAILED"` and `result_dict["reason"] = "ADMISSION_TRACE_INVALID"` whenever `not validated_trace.valid`, any completed request row has `not qr.state_qualified`, or `_admission_collector` raises.
6. **End-to-End Local HTTP Server Integration Tests (`tests/test_nvidia_campaign.py`):**
   - Updated `test_t5_remediation_production_runtime_hooks_none_with_local_http_server` and added `test_t5_cli_end_to_end_without_runtime_hooks` so the local `ThreadingHTTPServer` serves only `/health`, `/metrics`, `/v1/models`, and `/v1/chat/completions` SSE while appending real Condition C `AdmissionEvent` JSONL records to disk, verifying Condition B non-zero collector event rejection, `state_qualified is True`, `C_adm is not None`, and `Q_adm is not None` in `observations.json` after `collect`, and verifying that a corrupted Condition C trace fails closed (`rc == 2`, `status == "FAILED"`, `reason == "ADMISSION_TRACE_INVALID"`).

### Round 4 User Review Remediation (7 Blockers)
1. **Blocker 1 — Real-Clock Warm-up Rate Pacing, Field Alignment, and Deadline Bounding (`src/paper1/nvidia_runtime.py`, `src/paper1/nvidia_campaign.py`):**
   - Updated `plan_cell_warmup` (`src/paper1/nvidia_campaign.py:348-383`) to emit aligned rate/concurrency fields (`warmup_rate_rps`, `arrival_rate_rps`, `rate_rps`, `client_concurrency`, `concurrency`) matching `NvidiaRuntime.run_warmup`.
   - Updated `NvidiaRuntime.run_warmup` (`src/paper1/nvidia_runtime.py:3850-4050`) to pace open-loop warm-ups (`E3`, `E4`, `E5`) on real clocks via `time.sleep` bounded by the remaining warm-up deadline (`warmup_deadline_s`), and bounded every `backend.generate()` / `future.result(timeout=rem_s)` call by the remaining warm-up deadline (`WarmupTimeoutError`).
   - Updated `verify_warmup_result` (`src/paper1/nvidia_runtime.py:2506-2548`) to reject warm-ups where `(min_completed - 1) / rate_rps > max_elapsed_s` (`WarmupTimeoutError`) or `elapsed_s < 0.8 * ((completed - 1) / rate_rps)` (`WarmupConvergenceError`), such as E4 at `0.006` rps completing 200 requests in `0.028s`.
2. **Blocker 2 — Preserving Already-Sent Request Results When Safety Cap Reached (`src/paper1/nvidia_runtime.py:5008-5363`):**
   - Removed the early `if abort_event.is_set(): return` exit inside `_execute_single_request` after `run_with_timeout` returns, so hitting the 512 in-flight safety cap stops new dispatches (`unsent_count` / `GENERATOR_CAP_REACHED`) while still collecting and recording `completed_count`, `cancelled_count`, `timed_out_count`, and `observations` for all requests already dispatched before the cap was reached.
3. **Blocker 3 — Overhead Qualification `FIXED_LENGTH` & Achieved Length Pairing (`src/paper1/nvidia_qualification.py:1207-1349`):**
   - Updated `_extract_probe_workload_signature` and `_convert_probe_measurement` to require consistent integer values across all alias fields (`input_tokens`/`prompt_tokens`, `output_tokens_max`/`max_tokens`, `output_tokens_actual`/`output_tokens`/`usage.completion_tokens`, `generation_mode`/`length_mode`), reject `NATURAL_EOS` in overhead qualification blocks, and enforce `output_tokens_actual == output_tokens_max` and `finish_reason == "length"` across Conditions A, B, and C.
4. **Blocker 4 — `DEADLINE-CAL` Provenance & Request Accounting Across All Input Forms (`src/paper1/nvidia_calibration.py:305-324, 931-1115`):**
   - Updated `run_deadline_calibration` and `_compute_deadline_grid` to enforce Runbook §9 accounting across `PilotRunEvidence` and `Mapping` inputs: explicit `stage == "DEADLINE-CAL"`, `model_id`, `seed == 101`, `attempted_requests == 1100` (all 1,100 as measured attempts with up to 100 failures permitted), `completed_requests >= 1000`, and `len(engine_total_ms) == completed_requests`, while rejecting bare `{"engine_total_ms": [100] * 1000}` or raw `Sequence` inputs.
5. **Blocker 5 — Fail-Closed `/metrics` Parsing (`src/paper1/nvidia_commands.py:330-437`):**
   - Updated `_fetch_prometheus_metrics` to require both `vllm:num_requests_running` (or `vllm_num_requests_running`) and `vllm:num_requests_waiting` (or `vllm_num_requests_waiting`) with finite non-negative integer values, raising `ValueError` instead of defaulting missing gauges to `running=0, waiting=0, drained=True`.
6. **Blocker 6 — True `burst4` ($C=4$) and `burst32` ($C=32$) Concurrency Waves in Production Qualification (`src/paper1/nvidia_commands.py:885-1070`):**
   - Sized `shared_pool = ThreadPoolExecutor(max_workers=32)` in `_build_production_qualify_probes`, executed the 20 setup requests sequentially before verifying `/metrics` drain, and dispatched measured requests in synchronized waves of size `wave_step = max(1, int(_reg_conc))` (`4` for `burst4`, `32` for `burst32`) with `/metrics` drain verification between waves and mid-wave active+waiting polling.
7. **Blocker 7 — Three-Part Identity Chain Reconciliation for `request_id=None` Collector Events (`src/paper1/nvidia_runtime.py:2172-2355`, `src/paper1/nvidia_commands.py:564-684, 784-856`):**
   - Added `reconcile_admission_events_and_requests(events, requests)` to link `request_id <-> response_id/external_request_id <-> engine_request_id` across `QUEUED` (where `request_id is None` and only `engine_request_id` is known) and `FIRST_SCHEDULED`/`COMPLETED` events before filtering by `target_request_ids` or `request_id_prefix`.

---

## 3. Verification Commands & Output Summary

- **Pytest (T5 + admission + evidence + contract suites):**
  - Command: `.venv/bin/pytest -q tests/backends/test_openai_stream.py tests/test_nvidia_qualification.py tests/test_nvidia_calibration.py tests/test_nvidia_runtime.py tests/test_nvidia_campaign.py tests/test_vllm_admission.py tests/test_nvidia_evidence.py tests/test_nvidia_contract.py`
  - Result: `208 passed` (`167 passed` in the 6 T5 + admission test files)
- **Ruff (all `src/paper1/` and `tests/` Python files):**
  - Command: `.venv/bin/ruff check src/paper1/ tests/`
  - Result: `All checks passed!`
- **Whitespace / Formatting Check:**
  - Command: `git diff --check`
  - Result: exit `0` (clean)
- **Protected Historical Evidence Checkpoints:**
  - Verified all 8 SHA-256 digests in `docs/decisions/2026-10-16-nvidia-remediation-baseline.md` Section 3 plus `inputs/upstream/vllm-0.25.0-702f4814-source/manifest.json` (`e3277fa307b2155c6925624b763783957b0003a807a2d07b8e360026d2339d4d`) remain unchanged.

