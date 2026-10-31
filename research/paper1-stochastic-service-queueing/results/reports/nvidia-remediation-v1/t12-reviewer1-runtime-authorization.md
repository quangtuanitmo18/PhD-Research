# T12 Independent Release Audit — Reviewer 1: Runtime End-to-End, Release & Authorization (`Track 1`)

- **Audit Task:** `T12` — Independent Release Audit and GPU Rental Gate (`G1 OFFLINE_VERIFIED`)
- **Auditor Role:** Independent Reviewer 1 — Runtime End-to-End, Release & Authorization Auditor
- **Reviewer Conversation ID:** `46927bf8-8a73-41d7-a7a3-6d66c3381832`
- **Audit Scope:** Track 1 (`R01`–`R06`, `R10`–`R13`) across `src/paper1/nvidia_*.py`, `environment/nvidia/*`, and Track 1 regression suites (`tests/test_nvidia_*.py`, `tests/test_warmup_clock_contract.py`)
- **Target Worktree:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing`
- **Release Descriptor Audited:** `environment/nvidia/release.json` (`schema_version = "paper1-nvidia-release-v2"`, `release_id = "paper1-nvidia-20261022-r1"`, `build_code_sha256 = "34416249e1fb78e5e3b3fb397f25897538fbb7f4221fa6ca7802e5bf009decbe"`)
- **Audit Mode:** Strictly read-only, adversarial code and test inspection (zero files modified)

---

## 1. Executive Verdict

**Verdict: `APPROVED`**

All ten Track 1 remediation findings (**`R01`**, **`R02`**, **`R03`**, **`R04`**, **`R05`**, **`R06`**, **`R10`**, **`R11`**, **`R12`**, **`R13`**) are **100% remediated and closed offline (`CLOSED_OFFLINE`)** with fail-closed production enforcement and adversarial regression test coverage. Specifically:

1. **No Fake Pass / No Stub Execution (`R01`, `R02`):** `paper1ctl qualify` and `paper1ctl collect` cannot emit passing receipts or exit `0` without verified execution assets (`FULL_WEIGHTS_READY`), scope-bound and hash-bound authorization, verified upstream evidence (`preflight-report.json`, `qualification-report.json`, `calibration-report.json`, `schedule-freeze-report.json`), verified frozen `WARMUP` + `MEASUREMENT` open-loop schedules, and live runtime execution (`run_live_qualification_probes`, `NvidiaRuntime.run_warmup`, `NvidiaRuntime.drain_queue`, `NvidiaRuntime.execute_run`).
2. **Real Process Ownership & Bounded Budget Watchdog (`R03`, `R04`):** `paper1ctl stop-owned` verifies `(campaign_id, pid, pgid, start_identity, ownership_token)` before signaling, escalates `SIGTERM` $\to$ `SIGKILL` across process groups, retains `launcher.lock.json` on any `OwnershipError` or `ProcessStopError`, and never invokes provider billing/termination APIs. `BudgetWatchdog` enforces monotonic elapsed time and upper-bound USD accounting (`storage_reserve_usd + ceil(elapsed / billing_quantum_seconds) * billing_quantum_seconds * hourly_rate_usd / 3600`), persists cumulative usage across restarts in `manifest/budget-usage.json` and `manifest/campaign-ledger.json`, bounds nominal phase timeouts (`request=300s`, `drain=600s`, `warmup=1800s`, `startup=600s`) by remaining campaign budget, and quarantines locks before cleanup on timeout/budget breach.
3. **Cryptographic Asset & Release Integrity (`R05`, `R06`):** `paper1ctl prepare-assets` inspects every model directory on disk (`config.json`, `tokenizer_config.json`, `tokenizer.json`, `LICENSE`/`NOTICE`, `REVISION`, `model.safetensors.index.json`, and all safetensors shards including header JSON, tensor key sets, byte extents, `metadata.total_size`, and pinned 64-hex `weight_file_digests`), blocks unapproved network downloads by default, and separates `TOKENIZER_ONLY` (`execution_ready = False`) from `FULL_WEIGHTS_READY` (`execution_ready = True`). `paper1ctl release-check` enforces `paper1-nvidia-release-v2` across all `77` allowlisted source files (`REQUIRED_RELEASE_SOURCE_FILES`), forbids self-referential `release.json` digests, and separates Layer 1 descriptor verification (`--descriptor-only`) from Layer 2 build receipt verification (`G2_DOCKER_IMAGE_BUILD`).
4. **Evidence Digest Completeness, Dual-Model Qualification, Docker Contract & Operator Workflow Alignment (`R10`, `R11`, `R12`, `R13`):** Qualification digests cover all measurement payloads (`blocks`, `e0_checks`, `state_checks`, `raw_file_inventory`); qualification requires both `main7b` and `external3b` (`72` paired A/B/C rows = `3024` attempts per model, `6048` total); `environment/nvidia/Dockerfile` patches vLLM in `/usr/bin/python3` (`PAPER1_UPSTREAM_PYTHON`) before creating `/opt/paper1-harness-venv` (`PAPER1_HARNESS_VENV`) via locked `uv sync --frozen --no-dev --no-editable`; and `OPERATOR_HANDOFF.md` (`O01`–`O13`), `prepare-operator-inputs.py`, `session.env`, `paper1ctl export`, and `paper1ctl verify-copy` (`paper1-nvidia-copy-receipt-v2`, `state = "COPY_VERIFIED"`) are fully synchronized.

---

## 2. Finding-by-Finding Audit Matrix (`R01`–`R06`, `R10`–`R13`)

### Summary Matrix

| ID | Severity | Finding Title | Status | Primary Production Implementation (`file:line`) | Primary Regression Tests (`file:line`) |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **`R01`** | **P0** | `paper1ctl qualify` fake pass without runtime probes | `CLOSED_OFFLINE` | `src/paper1/nvidia_commands.py:1868-2004`<br>`src/paper1/nvidia_qualification.py:661-868, 1608-1758`<br>`src/paper1/nvidia_evidence.py:106-195` | `tests/test_nvidia_campaign.py:791-955, 1862-2706`<br>`tests/test_nvidia_qualification.py:269-304, 353-1288` |
| **`R02`** | **P0** | `paper1ctl collect` fake `COMPLETE` with 0 dispatches | `CLOSED_OFFLINE` | `src/paper1/nvidia_commands.py:2486-2926, 3179-3497`<br>`src/paper1/nvidia_campaign.py:398-1390`<br>`src/paper1/nvidia_runtime.py:2546-2911, 4524-5436, 5719-6619` | `tests/test_nvidia_campaign.py:676-695, 896-936, 1058-2934`<br>`tests/test_nvidia_runtime.py:2410-2886`<br>`tests/test_warmup_clock_contract.py:223-761` |
| **`R03`** | **P0** | `paper1ctl stop-owned` deletes lock without killing process | `CLOSED_OFFLINE` | `src/paper1/nvidia_commands.py:3728-3741`<br>`src/paper1/nvidia_runtime.py:1779-2435, 3784-3890` | `tests/test_nvidia_runtime.py:526-762`<br>`tests/test_nvidia_campaign.py:938-955, 1001-1056` |
| **`R04`** | **P0** | Invalid scope/hash/budget still dispatches or hangs past ceiling | `CLOSED_OFFLINE` | `src/paper1/nvidia_evidence.py:106-195, 252-400`<br>`src/paper1/nvidia_runtime.py:197-342, 871-1731` | `tests/test_nvidia_evidence.py:37-173, 603-803, 1133-1331`<br>`tests/test_nvidia_runtime.py:69-524`<br>`tests/test_nvidia_campaign.py:958-1000` |
| **`R05`** | **P0** | `prepare-assets` writes passing receipt on empty/unverified dir | `CLOSED_OFFLINE` | `src/paper1/nvidia_release.py:672-732, 790-1118, 1194-2011, 3030-3104`<br>`src/paper1/nvidia_commands.py:404-508, 3500-3595` | `tests/test_nvidia_release.py:271-490, 517-648, 692-964`<br>`tests/test_nvidia_release_integration.py:115-366, 674-714` |
| **`R06`** | **P0** | `release-check` accepts arbitrary schema / incomplete file digests | `CLOSED_OFFLINE` | `src/paper1/nvidia_release.py:179-268, 2108-2656`<br>`src/paper1/nvidia_commands.py:3597-3660`<br>`environment/nvidia/release.json:1-259` | `tests/test_nvidia_release_integration.py:368-551, 635-673`<br>`tests/test_nvidia_release.py:649-690` |
| **`R10`** | **P1** | Qualification digest excludes measurement arrays (`blocks`, etc.) | `CLOSED_OFFLINE` | `src/paper1/nvidia_evidence.py:568-619, 897-941, 1024, 1078`<br>`src/paper1/nvidia_qualification.py:846-868` | `tests/test_nvidia_evidence.py:185-197, 433-579`<br>`tests/test_nvidia_qualification.py:353-420` |
| **`R11`** | **P1** | Qualification duplicates `main7b` instead of testing `external3b` | `CLOSED_OFFLINE` | `src/paper1/nvidia_qualification.py:569-590, 680-780, 1629-1728` | `tests/test_nvidia_qualification.py:353-383, 819-863` |
| **`R12`** | **P1** | `Dockerfile` uses wrong Python interpreter & omits build assets | `CLOSED_OFFLINE` | `environment/nvidia/Dockerfile:11-13, 38-70`<br>`src/paper1/nvidia_release.py:2014-2105, 2664-2920`<br>`environment/nvidia/build-release.sh:1-113` | `tests/test_nvidia_release.py:492-515`<br>`tests/test_nvidia_release_integration.py:553-633, 715-891` |
| **`R13`** | **P1** | CLI flags, `export`, `verify-copy`, and `OPERATOR_HANDOFF.md` drift | `CLOSED_OFFLINE` | `environment/nvidia/OPERATOR_HANDOFF.md:55-341`<br>`environment/nvidia/prepare-operator-inputs.py:1-592`<br>`environment/nvidia/session.env:1-101`<br>`src/paper1/nvidia_commands.py:28-103, 3662-3726`<br>`src/paper1/nvidia_campaign.py:1769-2089` | `tests/test_nvidia_operator_workflow.py:47-1323`<br>`tests/test_nvidia_release_integration.py:840-891` |

---

### Detailed Finding-by-Finding Verification

#### `R01` (P0): `paper1ctl qualify` Fake Pass Blocked
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_commands.py:1868-2004` (`_run_qualify_cmd`):
    - Calls `_verify_execution_assets_ready` (`lines 1885-1890`) to require verified `FULL_WEIGHTS_READY` model assets before any stage execution.
    - Calls `_require_valid_manifest_authorization(..., stage_scope="qualify")` (`lines 1891-1898`) to validate the `paper1-nvidia-authorization-v1` document against `manifest/stage-manifest.json` (`stage_scope == "qualify"`).
    - Reads and cryptographically verifies `manifest/preflight-report.json` via `verify_preflight_report`, rejecting missing or failed preflight (`not pre_rep.preflight_ok`, `lines 1899-1919`).
    - Instantiates `BudgetWatchdog` (`lines 1905-1914`) and invokes `watchdog.check_and_advance("stage_boundary")` before and after qualification (`lines 1915, 1991`).
    - Builds real runtime probes via `_build_production_qualify_probes` (`lines 974-1482`, invoked at `lines 1953-1962`). If neither explicit test hooks nor valid production runtime probes can be constructed, returns exit code `2` immediately without writing any qualification artifact (`lines 1963-1964`).
    - Executes `run_live_qualification_probes` (`lines 1966-1975`) and `run_qualification` (`lines 1978-1987`). If `q_rep.status != "QUALIFIED"` or `not q_rep.main_allowed`, returns exit code `2` without writing `qualification-report.json` or `qualification.json` (`lines 1988-2000`).
  - `src/paper1/nvidia_qualification.py:661-868` (`run_qualification`) and `1608-1758` (`run_live_qualification_probes`):
    - Requires live `e0_probe_runner`, `state_probe_runner`, and `overhead_block_runner` (`lines 1621-1628`).
    - Executes E0 contract checks, state admission checks, and `72` paired A/B/C overhead blocks across both `main7b` and `external3b` (`3024` attempts per model, `6048` total), verifying Condition C/B latency ratio upper 95% CI `< 1.05` and Condition B/A fidelity `[0.95, 1.05]` (`lines 680-835`).
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_campaign.py:791-818` (`test_qualify_rejects_bad_authorization`)
  - `tests/test_nvidia_campaign.py:820-955` (`test_t0_blocks_fake_pass_receipts_and_empty_release_manifest`)
  - `tests/test_nvidia_campaign.py:1862-2706` (`test_t5_remediation_production_runtime_hooks_none_with_local_http_server`)
  - `tests/test_nvidia_qualification.py:269-304` (`test_inconclusive_overhead_blocks_main`)
  - `tests/test_nvidia_qualification.py:353-1288` (`test_t5_qualification_rejects_duplicates_bad_parity_and_serializes_roundtrip`, including `lines 819-863` testing missing/failing E0, state, and unpaired block probes)

#### `R02` (P0): `paper1ctl collect` Zero-Dispatch Exit `0` Blocked
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_commands.py:3179-3497` (`_run_collect_cmd`):
    - Enforces `_verify_execution_assets_ready` (`lines 3197-3203`), `_require_valid_manifest_authorization(..., stage_scope="main")` (`lines 3204-3211`), `verify_manifest_integrity(campaign_dir, require_main_schema=True, expected_stage_scope="main")` (`lines 3224-3229`), and `validate_approvals` (`lines 3230-3234`).
    - Calls `_resolve_and_verify_collect_warmup_schedule` (`lines 2792-2926`, invoked at `lines 3303-3318`) and `_verify_existing_frozen_schedule_dir` (`lines 2486-2701`) to verify that the frozen schedule directory (`manifest.json` + `concrete-open-loop-schedules.jsonl`) matches `main-manifest.json["raw_file_inventory"]` and covers both `WARMUP` and `MEASUREMENT` phases.
    - Wires `OpenAIStreamingBackend(..., use_http_sse=True)` (`lines 3337-3343`) and `NvidiaRuntime` (`lines 3425-3445`) with `FROZEN_WARMUP_SCHEDULE` verification across all open-loop runs (`lines 3447-3478`).
    - Runs `CampaignRunner(...).resume_collection()` (`lines 3482-3493`) and returns `0` if and only if `final_state is CampaignState.CAPTURE_COMPLETE` else `2` (`line 3496`).
  - `src/paper1/nvidia_campaign.py:398-1390` (`CampaignRunner`):
    - Rejects any non-main manifest or unapproved `approvals.json` (`lines 462-530`).
    - In `resume_collection()` (`lines 933-1278`), enforces server restart at macroblock boundaries, warm-up verification (`verify_warmup_result`), queue drain verification (`verify_drain_evidence`), and `backend.execute_run`. Marks any run with `completed_count < run.completion_target` as `RunStatus.PARTIAL` (`reason = "INSUFFICIENT_COMPLETIONS"`, `lines 1254-1256`).
  - `src/paper1/nvidia_runtime.py:2546-2911` (`verify_warmup_result`), `4524-5396` (`run_warmup`), `5398-5436` (`drain_queue`), `5719-6619` (`execute_run`):
    - Fails closed (`WarmupConvergenceError` / `DrainFailureError`) when no real backend/probe is configured (`lines 4541-4552, 5402-5406`).
    - Enforces relative phase-clock pacing (`t_phase = clock() - phase_origin_mono_s`) against verified `FROZEN_WARMUP_SCHEDULE` offsets (`_resolve_warmup_schedule`, `lines 4209-4522`), non-overlapping 50-completion windows (`r_hat = 49 / (t_last - t_first)`), and full admission-trace reconciliation (`validate_admission_trace`, `join_state`).
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_campaign.py:676-695` (`test_advance_campaign_and_paper1ctl_commands`)
  - `tests/test_nvidia_campaign.py:896-936` (`test_t0_blocks_fake_pass_receipts_and_empty_release_manifest`)
  - `tests/test_nvidia_campaign.py:1058-1106` (`test_t5_campaign_runner_rejects_bare_warmup_and_undrained_queue_before_measurement`)
  - `tests/test_nvidia_campaign.py:1108-1860` (`test_t5_cli_preflight_qualify_estimate_freeze_collect_and_local_mock_canary`)
  - `tests/test_nvidia_campaign.py:1862-2934` (`test_t5_remediation_production_runtime_hooks_none_with_local_http_server`, `test_t5_cli_end_to_end_without_runtime_hooks`)
  - `tests/test_nvidia_runtime.py:2410-2886` (fail-closed `run_warmup`/`drain_queue`, real E2 `C=4` concurrency, E3 async open-loop dispatch, workload bundle binding, 1 Hz telemetry, and `TIMED_OUT` quarantine)
  - `tests/test_warmup_clock_contract.py:223-761` (`test_epoch_invariance_with_prior_campaign_usage`, `test_real_clock_positive_warmup_schedule`, `test_frozen_warmup_offsets_and_identity`)

#### `R03` (P0): `paper1ctl stop-owned` Lock-Only Deletion Fixed
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_commands.py:3728-3741`: Dispatches `stop_owned_campaign(campaign_dir, campaign_id=args.campaign)` and returns `2` on `OwnershipError`, `ProcessStopError`, `ValueError`, or `OSError`.
  - `src/paper1/nvidia_runtime.py:1779-1929` (`acquire_launcher_lock_atomic`), `1931-2064` (`_validate_lock_record_dict`, `_verify_live_process_matches_record`), `2082-2192` (`_collect_targets_from_files`), `2194-2435` (`stop_owned_campaign`), `3784-3890` (`NvidiaRuntime.spawn_owned_process`, `NvidiaRuntime.stop_owned`):
    - Spawns owned child processes in dedicated process groups (`start_new_session=True`), injecting `PAPER1_CAMPAIGN_ID` and `PAPER1_OWNERSHIP_TOKEN` into child environments and recording `pid`, `pgid`, kernel `start_identity` (macOS `proc_pidinfo` `pbi_start_tvsec:pbi_start_tvusec` or Linux `/proc/<pid>/stat` field 22), and `ownership_token` in `manifest/launcher.lock.json` and `manifest/owned-processes.json`.
    - Acquires an exclusive flock (`_acquire_ownership_flock`), verifies every live target's `campaign_id`, `pgid`, `start_identity`, and environment `ownership_token` before sending any signal, and writes `manifest/stop-in-progress.json`.
    - Sends `SIGTERM` to verified process groups/PIDs, waits up to `term_timeout_s`, re-verifies `start_identity` on survivors (preventing PID-reuse kills), and escalates to `SIGKILL` up to `kill_timeout_s`.
    - Retains `launcher.lock.json` if any `OwnershipError` or `ProcessStopError` occurs (`lines 2262-2276, 2357-2373`). Unlinks `launcher.lock.json` and writes `stop-owned-report.json` (`schema_version = "paper1-nvidia-stop-owned-v2"`, `provider_terminated = False`) only after all owned processes and process-group members are confirmed dead (`lines 2375-2434`).
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_runtime.py:526-640` (`test_stop_owned_terminates_real_cpu_child_process_and_escalates_term_to_kill`)
  - `tests/test_nvidia_runtime.py:642-762` (`test_stop_owned_refuses_foreign_process_pid_reuse_and_failed_kill_keeps_lock`)
  - `tests/test_nvidia_campaign.py:938-955` (`test_t0_blocks_fake_pass_receipts_and_empty_release_manifest`)
  - `tests/test_nvidia_campaign.py:1001-1056` (`test_t2_campaign_runner_budget_ceiling_and_stop_owned_ownership`)

#### `R04` (P0): Invalid Scope/Hash/Budget Zero-Dispatch & Bounded Cancellation
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_evidence.py:106-195` (`validate_authorization`) and `252-400` (`load_consumed_authorizations`, `record_authorization_usage`):
    - Enforces `schema_version == "paper1-nvidia-authorization-v1"`, rejects request templates (`request_status == "PENDING_HUMAN_APPROVAL"`), binds `manifest_sha256`, `run_scope`, and `stage_scope`, requires positive finite non-boolean `max_seconds > 0` and `max_usd > 0`, rejects shell command fields, enforces `expires_at_epoch_s`, and blocks replayed `execution_id` / `authorization_sha256` via `.consumed-authorizations.json` (preserving corrupted registry files and failing closed).
  - `src/paper1/nvidia_runtime.py:197-342` (`WatchdogCancellationToken`) and `871-1731` (`BudgetWatchdog`):
    - Tracks monotonic elapsed time and conservative upper-bound USD (`storage_reserve_usd + hourly_rate_usd * ceil(elapsed / billing_quantum_seconds) * billing_quantum_seconds / 3600`), rejecting `storage_reserve_usd >= max_usd` in `__init__` (`lines 941-952`) with zero dispatches.
    - Persists cumulative usage to `manifest/budget-usage.json` (`paper1-nvidia-budget-usage-v2`) and cross-checks `manifest/campaign-ledger.json` on load (`_load_persisted_usage`, `lines 1037-1228`), failing closed if `budget-usage.json` is deleted, corrupted, or rolled back below ledger history.
    - Bounds nominal phase timeouts (`request=300s`, `drain=600s`, `warmup=1800s`, `startup=600s`) by remaining campaign seconds and USD ceiling (`effective_timeout`, `lines 1411-1450`).
    - Executes work under `run_with_timeout` (`lines 1451-1731`), quarantining `launcher.lock.json` (`_quarantine_lock_if_present`, `lines 974-998, 1512-1520`) before running bounded cancellation and `stop_owned` cleanup.
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_evidence.py:37-173` (`test_authorization_binds_scope_and_hash`, `test_validate_authorization_rejects_malformed_inputs`)
  - `tests/test_nvidia_evidence.py:603-803` (`test_p1_2_runner_rejects_missing_run_scope_and_self_compared_manifest_hash`, `test_p1_3_expired_authorization_and_post_completion_replay_are_rejected_by_default`)
  - `tests/test_nvidia_evidence.py:1133-1331` (`test_p1_r3_2_runner_and_collect_reject_stage_manifest_and_require_main_manifest_and_approvals`, `test_p1_r3_3_corrupted_replay_registry_or_ledger_fails_closed_and_preserves_file`)
  - `tests/test_nvidia_runtime.py:69-179` (`test_runtime_import_has_no_live_side_effects_and_rejects_bad_authorization_or_zero_budget`)
  - `tests/test_nvidia_runtime.py:181-282` (`test_budget_watchdog_bounds_nominal_timeouts_and_stops_mid_run_with_partial_counts`)
  - `tests/test_nvidia_runtime.py:284-524` (`test_cumulative_budget_persists_across_resume_and_blocks_reset_on_harness_restart`)
  - `tests/test_nvidia_campaign.py:958-1000` (`test_t2_campaign_runner_budget_ceiling_and_stop_owned_ownership`)

#### `R05` (P0): `prepare-assets` Receipt-Only Bypass Fixed
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_release.py:672-732` (`_inspect_safetensors_file`), `790-1118` (`verify_model_asset_directory`), `1194-1724` (`prepare_release_assets`), `1750-2011` (`verify_prepared_assets_receipt`), `3030-3104` (`verify_authorization`):
    - Verifies `config.json`, `tokenizer_config.json`, `tokenizer.json`, `LICENSE`/`NOTICE`, `REVISION` (exact 40-hex commit match), `model.safetensors.index.json`, and all required `.safetensors` shards (`4` shards for `main7b`, `2` shards for `external3b`).
    - Parses every `.safetensors` shard header, validates tensor `dtype`/`shape`/`data_offsets`, confirms exact file byte length (`8 + header_len + max_end == file_size`), verifies shard tensor keys match `weight_map`, verifies `metadata.total_size`, and requires 64-hex `weight_file_digests` for every weight file (`MISSING_PINNED_WEIGHT_DIGEST` / `WEIGHT_SHA256_MISMATCH`).
    - Blocks `--download-pinned-snapshot` unless an explicit authorization bound to `release_descriptor_sha256` with `run_scope == "prepare-assets"` and `stage_scope == "prepare-assets"` is provided (`lines 1255-1284, 3030-3104`).
    - Separates `TOKENIZER_ONLY` (`full_weights_ready = False`, `execution_ready = False`) from `FULL_WEIGHTS_READY` (`full_weights_ready = True`, `execution_ready = True`), stages materialization atomically without overwriting existing directories/receipts, and re-verifies on-disk files during `verify_prepared_assets_receipt`.
  - `src/paper1/nvidia_commands.py:404-508` (`_verify_execution_assets_ready`) and `3500-3595` (`prepare-assets` CLI handler): Blocks `preflight`, `qualify`, `estimate`, `freeze`, and `collect` unless `verify_prepared_assets_receipt(..., require_full_weights=True)` succeeds with `execution_ready == True`.
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_release.py:271-346` (`test_r14_prepare_assets_fails_closed_on_empty_missing_or_mismatched_files`)
  - `tests/test_nvidia_release.py:348-408` (`test_r14_r15_receipt_tampering_and_tokenizer_only_separation`)
  - `tests/test_nvidia_release.py:410-490` (`test_r14_safetensors_extent_key_total_size_and_weight_digest_validation`)
  - `tests/test_nvidia_release.py:517-588` (`test_p1_1_production_release_rejects_synthetic_weights_and_enforces_pinned_weight_digests`)
  - `tests/test_nvidia_release.py:590-648` (`test_p1_2_malformed_and_mismatched_receipts_fail_closed`)
  - `tests/test_nvidia_release.py:692-964` (`test_p1_3_non_destructive_staging_and_no_overwrite_guarantees`, `test_p1_4_download_authorization_requires_exact_release_sha256_and_prepare_assets_scope`, `test_r3_*`)
  - `tests/test_nvidia_release_integration.py:115-366` (`test_cli_prepare_assets_failure_and_success_modes`, `test_tokenizer_only_assets_blocked_across_all_execution_commands`)

#### `R06` (P0): `release-check` Arbitrary Schema & Incomplete Digest Bypass Fixed
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_release.py:179-268` (`REQUIRED_RELEASE_SOURCE_FILES` — `77` files, `FORBIDDEN_SELF_HASH_FILES`), `2108-2445` (`verify_release_descriptor`), `2458-2608` (`verify_release_and_receipt`), `2611-2656` (`write_build_delivery_receipt`):
    - Enforces `schema_version == "paper1-nvidia-release-v2"`, pinned container image digests (`upstream_index_digest` and `linux_amd64_digest`), pinned vLLM commit/manifest SHA-256, pinned patch SHA-256, `contract_sha256`, `workload_assets.manifest_sha256`, `models`, `dockerfile_contract`, exact `77`-file `file_digests` coverage, and `build_code_sha256`.
    - Explicitly rejects self-referential `release.json` entries in `file_digests` (`SELF_REFERENTIAL_FILE_DIGEST`, `lines 2348-2353`).
    - Separates Layer 1 (`descriptor_verified` via `--descriptor-only`) from Layer 2 (`release_ready`, which requires a verified `paper1-nvidia-build-receipt-v2` with matching `release_descriptor_sha256` and `build_code_sha256`; otherwise `G2_DOCKER_IMAGE_BUILD` remains in `pending_gates` and `release-check` exits `2`).
  - `src/paper1/nvidia_commands.py:3597-3660` (`release-check` CLI handler).
  - `environment/nvidia/release.json:1-259` (`paper1-nvidia-release-v2`, `build_code_sha256 = "34416249e1fb78e5e3b3fb397f25897538fbb7f4221fa6ca7802e5bf009decbe"`).
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_release_integration.py:368-551` (`test_release_check_complete_inventory_and_one_byte_mutation_detection`)
  - `tests/test_nvidia_release_integration.py:635-673` (`test_p1_2_p1_4_p1_5_cli_receipts_download_auth_and_clean_bundle_self_verification`)
  - `tests/test_nvidia_release.py:649-690` (`test_p1_2_malformed_and_mismatched_receipts_fail_closed`)

#### `R10` (P1): Qualification Digest Excludes Measurement Data Fixed
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_evidence.py:568-619` (`qualification_report_payload`, `verify_qualification_report`), `897-941` (`verify_manifest_integrity`), `1024, 1078` (`build_main_manifest`):
    - `qualification_report_payload` serializes the full `blocks`, `e0_checks`, `state_checks`, `raw_file_inventory`, `source_sha256`, `config_sha256`, and `runtime_sha256` into the canonical payload before computing `evidence_sha256 = canonical_sha256(payload)` (`line 586`).
    - `verify_qualification_report` (`lines 589-619`) and `verify_manifest_integrity` (`lines 897-941`) recompute `canonical_sha256` over the full payload and cross-check every raw file in `raw_file_inventory` on disk, so mutating any single block latency or raw file invalidates `evidence_sha256` and blocks `estimate`, `freeze`, and `collect`.
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_evidence.py:185-197` (`test_qualification_digest_changes_when_measurement_values_change`)
  - `tests/test_nvidia_evidence.py:433-579` (`test_build_main_manifest_and_advance_campaign_recompute_upstream_evidence`)
  - `tests/test_nvidia_qualification.py:353-420` (`test_t5_qualification_rejects_duplicates_bad_parity_and_serializes_roundtrip`)

#### `R11` (P1): Qualification Duplicating `main7b` Instead of `external3b` Fixed
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `src/paper1/nvidia_qualification.py:569-590, 680-780` (`run_qualification`) and `1629-1728` (`run_live_qualification_probes`):
    - Enforces `len(models) == 2 and set(models) == {"main7b", "external3b"}` (`line 575`).
    - Tracks `seen_keys: set[tuple[str, str, int, str]]` across `(model_id, regime_id, block_index, condition)` (`lines 697-713`), rejecting any duplicate condition block with `DUPLICATE_CONDITION_BLOCK_{model_id}_{regime_id}_b{block_index}_{condition}`.
    - Requires all `72` rows (`2` models $\times$ `2` regimes `burst4`/`poisson` $\times$ `6` blocks $\times$ `3` conditions `A`/`B`/`C` = `3024` attempts per model, `6048` total) before setting `main_allowed = True`.
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_qualification.py:353-383` (`test_t5_qualification_rejects_duplicates_bad_parity_and_serializes_roundtrip`)
  - `tests/test_nvidia_qualification.py:819-863` (missing/unpaired block probes fail closed)

#### `R12` (P1): `Dockerfile` Wrong Interpreter & Missing Build Assets Fixed
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `environment/nvidia/Dockerfile:11-13, 38-70`:
    - Sets `PAPER1_UPSTREAM_PYTHON=/usr/bin/python3` and `PAPER1_HARNESS_VENV=/opt/paper1-harness-venv` (`lines 11-12`).
    - Copies `pyproject.toml`, `uv.lock`, `src`, `analysis`, `configs`, `experiments/patches`, `environment/nvidia`, both local tokenizer snapshots (`inputs/snapshots/...`), and `inputs/upstream/vllm-0.25.0-702f4814-source` (`lines 38-55`).
    - Locates and patches `vllm` using `"${PAPER1_UPSTREAM_PYTHON}"` **before** creating `/opt/paper1-harness-venv` (`lines 57-66`).
    - Populates `/opt/paper1-harness-venv` using `/usr/local/bin/uv sync --frozen --no-dev --no-editable --python "${PAPER1_UPSTREAM_PYTHON}"` (`lines 68-70`).
  - `src/paper1/nvidia_release.py:2014-2105` (`verify_dockerfile_contract`) and `2664-2920` (`stage_docker_build_context`, `package_release_transfer_bundle`): Statically enforces the Dockerfile ordering/interpreter/lockfile contract and stages clean build/transfer contexts excluding weights, secrets, and campaign outputs.
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_release.py:492-515` (`test_r17_vllm_patch_and_dockerfile_contract`)
  - `tests/test_nvidia_release_integration.py:553-633` (`test_build_release_staging_and_transfer_bundle_exclusions`)
  - `tests/test_nvidia_release_integration.py:715-891` (`test_p1_2_p1_4_p1_5_cli_receipts_download_auth_and_clean_bundle_self_verification`, `test_r3_docker_copy_layout_contains_self_verifiable_release`, `test_t7_operator_helper_and_handoff_survive_staging_and_docker_copy_layout`)

#### `R13` (P1): CLI Flags, `export`, `verify-copy`, and `OPERATOR_HANDOFF.md` Drift Fixed
- **Status:** `CLOSED_OFFLINE`
- **Production Implementation (`file:line`):**
  - `environment/nvidia/OPERATOR_HANDOFF.md:55-341`: Contains `13` machine-checkable step blocks (`<!-- t7-step: O01 -->` through `<!-- t7-step: O13 -->`) using only implemented `paper1ctl` subcommands (`release-check`, `prepare-assets`, `preflight`, `qualify`, `estimate`, `freeze`, `collect`, `export`, `verify-copy`, `stop-owned`) and `prepare-operator-inputs.py` subcommands (`stage`, `install-stage`, `candidate-main`), with `.tar` + `.SHA256SUMS` archives and `"state": "COPY_VERIFIED"`.
  - `environment/nvidia/prepare-operator-inputs.py:1-592`: Implements `prepare_stage_inputs`, `install_active_stage_manifest` (archiving prior stage manifests to `manifest/stage-history/` and failing closed if any lock/fence/active process exists), and `prepare_candidate_main_inputs` (emitting `PENDING_HUMAN_APPROVAL` request templates only).
  - `environment/nvidia/session.env:1-101`: Exports canonical release/workload/model/remote paths and verifies caller-supplied hashes against `release.json`.
  - `src/paper1/nvidia_commands.py:28-103` (`_build_parser`) and `3662-3726` (`export`, `verify-copy` CLI handlers).
  - `src/paper1/nvidia_campaign.py:1769-2089` (`export_campaign_archive`, `verify_campaign_copy`): Produces deterministic `.tar` + `.SHA256SUMS` with embedded `manifest/export-inventory.json` (`paper1-nvidia-export-inventory-v1`), verifies quiescent source state and post-tar snapshot invariance, and in `verify_campaign_copy` validates outer `.SHA256SUMS`, rejects symlinks/hardlinks/traversal/duplicate members/duplicate JSON keys, recomputes every member digest and campaign ledger rollup, and atomically writes `paper1-nvidia-copy-receipt-v2` (`state = "COPY_VERIFIED"`, `provider_termination_performed = False`).
- **Regression Test Coverage (`file:line`):**
  - `tests/test_nvidia_operator_workflow.py:47-223` (`test_export_*`)
  - `tests/test_nvidia_operator_workflow.py:225-467` (`test_copy_rejects_modified_observations_with_refreshed_outer_sum`, `test_verify_copy_*`, `test_cli_export_and_verify_copy_emit_json_and_structured_errors`)
  - `tests/test_nvidia_operator_workflow.py:469-847` (`test_stage_request_is_not_a_human_main_approval`, `test_prepare_operator_inputs_help_and_error_cases`, `test_active_stage_manifest_transition_preserves_qualify_history_and_blocks_on_failure`, `test_candidate_main_input_approval_matches_subsequent_freeze_and_writes_requests_only`)
  - `tests/test_nvidia_operator_workflow.py:867-1074` (`test_operator_handoff_step_blocks_and_parser_contract`, `test_session_env_contract_and_isolated_staged_copy`, `test_runtime_config_distinct_model_and_workload_paths_through_consumers`)
  - `tests/test_nvidia_operator_workflow.py:1076-1323` (`test_partial_copy_is_integrity_verified_not_capture_complete`, `test_complete_rehearsal_and_three_layer_transcript_separation`, `test_rehearsal_failure_branches_preserve_evidence_and_block_downstream`)

---

## 3. Gate Boundary Verification (`G0`, `G1` vs `G2`–`G5`)

| Gate | Status | Boundary Verification Evidence |
| :--- | :---: | :--- |
| **`G0` (`SAFE_BLOCKED`)** | **SATISFIED** | Tasks `T0`–`T11` are implemented and verified in the worktree; `environment/nvidia/release.json` (`paper1-nvidia-release-v2`) pins all `77` source/config/script/doc digests (`build_code_sha256 = 34416249e1fb78e5e3b3fb397f25897538fbb7f4221fa6ca7802e5bf009decbe`). |
| **`G1` (`OFFLINE_VERIFIED`)** | **SATISFIED (Track 1)** | All Track 1 findings (`R01`–`R06`, `R10`–`R13`) are closed offline with fail-closed runtime, release, and operator workflow enforcement. Offline rehearsal fixtures carry explicit `"evidence_kind": "OFFLINE_FIXTURE"` and `"no_production_use": "OFFLINE_REHEARSAL_FIXTURE_NOT_GPU_QUALIFICATION"`. |
| **`G2` (`READY_TO_RENT_FOR_QUALIFICATION`)** | **PENDING (Explicitly Gated)** | `environment/nvidia/release.json` sets `"built_image_digest_status": "PENDING_DOCKER_DAEMON_BUILD"`. Running `paper1ctl release-check` without `--descriptor-only` and without a Layer 2 build receipt returns exit code `2` with `"pending_gates": ["G2_DOCKER_IMAGE_BUILD"]` (`src/paper1/nvidia_release.py:2513-2593`). |
| **`G3` (`MAIN_READY`)** | **PENDING (Explicitly Gated)** | `environment/nvidia/release.json` sets `"weight_file_digests": {}` and `"full_weights_status": "PENDING_GPU_HOST_TRANSFER"`. Both `prepare-assets --require-full-weights` and live `preflight`/`qualify` fail closed until real model weight digests and a live NVIDIA A100 80GB pod pass `preflight` and `qualify` (`src/paper1/nvidia_release.py:1012-1047`, `src/paper1/nvidia_commands.py:1868-2004`). |
| **`G4` (`CAPTURE_COMPLETE + COPY_VERIFIED`)** | **PENDING (Explicitly Gated)** | `paper1ctl freeze` requires verified `preflight-report.json`, `qualification-report.json` (`status == "QUALIFIED"`, `main_allowed == True`), `calibration-report.json` (both `main7b` and `external3b`), and human-signed `approvals.json` (`paper1-nvidia-approvals-v2` bound to `manifest_sha256`), and `verify-copy` requires a quiescent exported `.tar` + `.SHA256SUMS` pair. |
| **`G5` (`SCIENTIFIC_DATA_SUFFICIENT / INCONCLUSIVE`)** | **PENDING (Explicitly Gated)** | Requires `G4` empirical `FINAL` evaluation (`scientific_acceptance = False` until sealed `FINAL` empirical artifacts are evaluated). |

---

## 4. Issues (`Critical P0/P1`, `Important P2`, `Minor P3`)

- **Critical (`P0` / `P1`):** `None`
- **Important (`P2`):** `None`
- **Minor (`P3`):** `None`

---

## 5. Declined to Judge

- **Track 2 & Track 3 Findings (`R07`–`R09`, `R14`–`R21`):** Assigned to Independent Reviewer 2 and Independent Reviewer 3.
- **Live Paid-GPU / Docker Daemon Execution (`G2`–`G5`):** Out of scope for offline gate `G1 OFFLINE_VERIFIED`; properly blocked by fail-closed code gates until operator execution on a Docker build host and rented NVIDIA A100 80GB pod.

---

## 6. Final Sign-Off

- **Reviewer:** Independent Reviewer 1 (Runtime End-to-End, Release & Authorization Auditor)
- **Reviewer Conversation ID:** `46927bf8-8a73-41d7-a7a3-6d66c3381832`
- **Track 1 Status (`R01`–`R06`, `R10`–`R13`):** `10 / 10 CLOSED_OFFLINE`
- **Gate `G1 OFFLINE_VERIFIED` Recommendation (Track 1):** **`APPROVED`**
