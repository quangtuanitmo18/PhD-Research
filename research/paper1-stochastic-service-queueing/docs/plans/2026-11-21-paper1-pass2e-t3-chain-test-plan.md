# Pass 2e, T3: the whole rental day as one CLI chain, without a GPU — plan

Status: APPROVED WITH CHANGES (review relayed 2026-11-21; §6 is binding where it differs from §1–§4).
Parent plan: `docs/plans/2026-11-20-paper1-pass2e-runtime-config-plan.md` §3 T3. Gate: T3 green on
the Mac and then in the built pass-2e image before rental 4.

## 1. What T3 must prove

Every operator step of the rental day runs through the real entry points. Each step reads only the
files the previous step wrote, with no hand-built runtime-config, no runtime hooks and no
monkeypatching of harness code. Only the hardware is replaced:

| Replaced | By | Why it is legitimate |
|---|---|---|
| `nvidia-smi`, GPU probes | a fake probe runner (the existing `make_system_probe_runner` seam) returning an A100 SXM 80 GB, driver 595, no foreign GPU process | no GPU on the Mac; the probe parsing is unit-tested |
| `python -m vllm.entrypoints.openai.api_server` | **a fake `vllm` package** on the upstream Python's path. It is started by the real lifecycle manager as a real subprocess. It serves `/health`, `/metrics` (incl. `vllm:kv_cache_usage_perc`, running/waiting), `/v1/completions`/chat SSE with usage and per-request metrics. It writes admission events and the receipt to `PAPER1_ADMISSION_LOG_PATH`, stamped with `PAPER1_CLOCK_DOMAIN_ID` | the CLI must spawn, health-check, drain and stop a real process, so T4 and D1/D3 are checked behaviourally; nothing in `src/` knows it is fake |
| HF weights | tiny placeholder files under the asset root, with REVISION, digests recorded the way prepare-assets does | weights are never read by the harness, only hashed |
| wall time | short windows (R0, Poisson, warm-up, rehearsal targets) through the **existing** runtime-config keys only where the T2 table lists them as intended defaults; never the signed keys | keeps the run to minutes; a signed key changed would be refused by `validate_v4_runtime_config` |

The fake server's event generator reuses the logic of `tests/raw_evidence_dryrun.py` (QUEUED,
SCHEDULED and terminal events that pass `validate_admission_trace`).

## 2. The chain (one test, steps in order)

1. `init-campaign` (v4 pilot, a synthetic built bundle as in `test_nvidia_init_campaign_v4`). D5
   derivation runs through the fake installed vLLM: the fake package carries the 24 pinned files,
   two of them patched.
2. `release-check`, `preflight` → `preflight_ok`, preflight report with an effective serving hash.
3. `stage --scope qualify --hourly-rate-usd 2.19` → sign with the real helper
   (`docs/plans/2026-11-17-…-sign-helpers.sh` logic) → `qualify` → QUALIFIED.
4. `stage --scope estimate …` → sign → `estimate`.
5. `candidate-main` (cost approval with `hourly_rate_usd`) → sign approvals → `freeze`.
6. `init-campaign --rehearsal --from-frozen` → rehearsal `collect` (4 runs) → `export` →
   `verify-copy` (to a temp results home).
7. Reduced pilot `collect`: the pilot's own runs, with targets reduced only through the rehearsal-style
   test hook that is already allowed (`test_allow_target_overrides`), or the first N runs by
   `run_ids`. To be decided in review: see §4, question 2.
8. On the Mac side: `measurement_report_v4 --rehearsal` and `diagnostics_v4 --rehearsal` on the
   copied rehearsal; the report has `timeouts` and `gaps`.

## 3. Checks inside the chain

- **Recording reader:** `runtime-config.json` is read through a recorder: a test-only wrapper of
  `_load_production_runtime_config` that wraps the dict and logs every `.get(key, default)` that
  returned the default. The test fails if a defaulted key is not in the T2 table's
  `INTENDED_DEFAULT` / `HOOK` / `NOT_IN_PILOT` classes. This is the one test-side wrapper. It
  observes and changes no value.
- **D1:** engine events carry `paper1-host-monotonic`. The same-clock check ran (the join's
  `same_client_engine_clock_domain` is true on the rows). Each run has `boot-id.json` and ledger
  boot ids.
- **D3:** the preflight serving hash equals every started server's hash. Each server is started with
  `PAPER1_CLOCK_DOMAIN_ID` in its environment, which the fake server echoes into a file.
- **D2:** the fake server cannot see the client's socket timeout. The recorder therefore asserts
  that `request_timeout_s` (300) and `drain_timeout_s` (300) were read from runtime-config and
  never defaulted. The report shows a TIMED_OUT count of 0 per cell.
- **D4:** each authorization and the main manifest carry `hourly_rate_usd` 2.19; the budget ledger
  uses it.
- **T4 behavioural:** a second, short chain injects a fault after the first server starts: the fake
  server answers 500 on `/metrics` during estimate, and collect is interrupted by a refused
  bundle. Each command must exit 2 with a `refused:`/`failed:` line, and **no fake-server process
  may survive** (checked by PID files the fake server writes and `os.kill(pid, 0)`).
- **T11:** every non-zero exit in the chain printed a reason line.

## 4. Questions for review

1. **Fake vLLM as a subprocess package** (above) vs. in-process hooks. The subprocess form is the
   only one that exercises spawn, health, drain, stop and the environment, which are exactly the
   failure classes of attempts 2 and 3. Cost: about 300–400 lines of test support. Recommended.
2. **Reduced pilot collect:** (a) run 2–3 real pilot runs at reduced targets through the existing
   test hook, or (b) skip the pilot collect and rely on the rehearsal collect, which is the same
   code path with the rehearsal flag. Recommended (a): the real-campaign branches
   (`_refuse_rehearsal…`, bundle verification without the flag) differ.
3. **In the image:** the same test runs inside the built image with the fake package on the
   upstream Python's path and the fake probe runner, with `--network none`. That is the T9 gate.

## 5. Not covered (stays for the A100 rehearsal)

Real CUDA and vLLM start-up, real admission timing, real KV metrics and throughput, cgroup quota,
MooseFS behaviour, Runpod networking.

## 6. Review of 2026-11-21: decisions and binding changes

- **Q1** fake vLLM as a subprocess package: yes.
- **Q2 (a)** reduced pilot collect with exactly 3 runs: one OPEN-DEV run with the sampler, one CL-MIX1
  7B closed-loop run, one 3B run (the model switch in the real-campaign branch). The target-override
  test hook is the **only** deviation from production; the recorder asserts that no other hook was used.
- **Q3** in the image with `--network none`: yes, with C3.

Changes:
- **C1 overlay.** Short windows go through **one overlay file** that lists every changed key. The test asserts:
  - the overlay keys are a subset of the T2 `INTENDED_DEFAULT` class and contain no signed key;
  - the init-written runtime-config, before the overlay, passes `validate_v4_runtime_config` and
    has every production key.
- **C2 D2 behavioural.** The fake server delays the first token of exactly one request by 35 s. That
  request must complete, with TIMED_OUT = 0; the old 30 s inactivity limit would have cut it.
- **C3 D5 on the real vLLM in the image.** The fake package is on the path only for the spawned
  server. `PAPER1_UPSTREAM_PYTHON` points to a wrapper:
  - only for `-m vllm.entrypoints.openai.api_server` (the lifecycle's launch) does it put the fake
    package first on `PYTHONPATH`;
  - every other call, including the `-c` probe that hashes the 24 installed files, goes to the real
    Python unchanged.

  In the image, D5 therefore reads the real patched vLLM: 24 files, with a difference set of exactly
  `{scheduler.py, request.py}`. On the Mac there is no vLLM, so the fake package carries the 24
  pinned files and D5 runs on them.
- **C4 launch flags.** The fake server refuses any launch flag that differs from the signed
  `[serving]` flags. It records the full launch command and its environment.
- **C5 interrupt and resume.** SIGTERM the harness in the middle of the reduced pilot collect, then
  rerun collect under the same boot id. Expected:
  - finished runs are kept;
  - the interrupted run follows the PARTIAL rule;
  - no orphan server survives.

  BOOT_ID_CHANGED is a separate test outside the chain (it needs a faked boot id).
- **C6 image layout.** In the image, run under the pod layout: a temp dir bound to `/workspace`.
- **C7 run time.** About 10 minutes or less, so that T3 stays in the full suite and runs at every T8.

## 7. Do the three validator rules hold for the real patched vLLM? (code reading, 2026-11-21)

Sources:
- the pinned upstream subset `inputs/upstream/vllm-0.25.0-702f4814-source/vllm/` (below: `U/`);
- the patch `experiments/patches/vllm-0.25.0-admission.patch`;
- three files **outside the subset**, read from the local pass-2d image (`ce3c0bb4…`, `docker run
  --network none … cat`, read only): `vllm/entrypoints/generate/base/serving.py`,
  `vllm/entrypoints/openai/engine/protocol.py`, `vllm/v1/engine/__init__.py`;
- the real A100 trace of attempt 3
  (`docs/evidence/stage-c-attempt3-2026-11/raw/…/admission-main7b-c-2.jsonl`).

**Common ground: one thread, one order.**
- All scheduler calls run on the engine-core busy loop, one after another (`U/v1/engine/core.py:1259-1267`):
  - `_process_input_queue()` calls `scheduler.add_request()`, which emits the QUEUED hook;
  - then `step()` (`core.py:479-517`) calls `schedule()` (SCHEDULED hook), `_process_aborts_queue()`
    (external-finish hook) and `update_from_output()` (completion hook), in that order.
- `step()` runs, and `step_with_batch_queue` does not, because the batch queue exists only when
  `max_concurrent_batches > 1` (`core.py:196-202, 221-222`). PP is 1 and async scheduling is off
  (`--no-async-scheduling`), both signed.
- The fake server got this order wrong because it had an HTTP thread and a scheduler thread.

| Rule | Holds in the real engine because | Lines |
|---|---|---|
| 1. QUEUED is in order with the recorded decisions | `add_request` records the native QUEUED event (`record_event(QUEUED)`, `time.monotonic()`) and calls the hook straight after it, on the busy-loop thread, between steps; no decision can be recorded in between | `U/v1/core/sched/scheduler.py:2033-2034`; patch hunk `@@ -2032` (hook right after `record_event`); `U/v1/engine/core.py:1269-1297` |
| 2. Schedule stamp after the previous completions | `scheduled_timestamp = time.monotonic()` is taken at the **start** of `schedule()` (`scheduler.py:430`), which begins only after the previous step's `update_from_output()` returned, completion hook included. Within one `schedule()`, preemptions use the same stamp (`:574`) and the decision hook runs at its end (patch `@@ -1031`) | `scheduler.py:430, 574, 971-972`; `core.py:490-505` |
| 3. Metrics parity with the envelope (≤ 1 µs) | see the paragraph below | — |

**Rule 3 in detail.** The metrics are built from the same timestamps the trace records:
- `queue_time_ms` = SCHEDULED − QUEUED event stamps;
- `time_to_first_token_ms` + `generation_time_ms` = `last_token_ts` − `scheduled_ts`
  (`build_per_request_timing_metrics`, image file `entrypoints/generate/base/serving.py:63-81`).
- `scheduled_ts` is the first SCHEDULED event (`U/v1/metrics/stats.py:418-422`). That is the same
  float as the trace's `native_scheduled_ns` (`scheduler.py:971-972`, passed as
  `scheduled_timestamp` to the hook).
- `last_token_ts` is `engine_core_timestamp` (`stats.py:402`), which is `outputs.timestamp`
  (`U/v1/engine/async_llm.py:676`). That is the `EngineCoreOutputs.timestamp` set in `__post_init__`
  at construction inside `update_from_output` (image `v1/engine/__init__.py:244-246`;
  `scheduler.py:1821`). The completion hook reads exactly this object (`engine_core_outputs`,
  patch `@@ -1821`).
- The real A100 trace agrees: the envelope is 4.9–8.7 µs before the collector's stamp, and
  all 12 events are in order.

**Verdict: rules 1–3 hold by construction for the real patched vLLM. No patch change.**

**But a harness defect was found while checking rule 3 (verified by running).**
- vLLM 0.25.0 reports per-request metrics as `queue_time_ms`, `time_to_first_token_ms`,
  `generation_time_ms`, `mean_itl_ms` and `tokens_per_second` (image
  `entrypoints/openai/engine/protocol.py:118-123`). They ride on a **separate final usage chunk
  with `choices: []`** (`U/vllm/entrypoints/openai/chat_completion/serving.py:765-790`).
- `nvidia_runtime._extract_api_durations` (`:4248-4295`) looks only for `api_queue_ms` / `queue_ms`,
  `api_ttft_after_schedule_ms` / `ttft_after_schedule_ms`, `api_decode_ms` / `decode_ms`, and some
  second-valued names. Fed the real fields it returns `(None, None, None, None)`; fed the dry-run
  names it returns the values (run 2026-11-21).
- With the real engine, every condition-C row would therefore have no API durations.
  `validate_admission_trace` adds `API_DURATION_MISSING` (`vllm_admission.py:3942`), so admission
  validation fails: the qualify state probe, and every collect run as `ADMISSION_TRACE_INVALID`.
- It was never seen because the dry-run harness, the tests and the T3 stage-1 fake all emitted the
  invented `api_*` names. The A100 attempts stopped before any validation of real rows.
  (`paper1.telemetry.parse_vllm_metrics` knows the real names but is not on the v4 path.)
- Engine ids are not affected: the admission join fills a missing row `engine_request_id` from the
  trace (`nvidia_runtime.py:4822-4853`).

**Consequence for T3:** the fake server must emit the real format, i.e. the real field names on a
final usage chunk with `choices: []`, and no invented `api_*` or `engine_request_id` fields.
Otherwise T3 would certify the wrong contract. The harness fix changes where W, S and their parts
are read from, which is measurement origin (Category B); it needs a signed note first.

Signed metric-names note pinned 2026-11-21: `docs/decisions/2026-11-21-paper1-v4-vllm-metric-names-note.md` SHA-256 `5d8a0d1d33e60fa857d23d598869617c50419b65b3c3eb2300f40e85a281422c`.

**Coverage move (2026-11-21).** Production-qualify coverage moved from
`tests/test_nvidia_campaign.py::test_t5_remediation_local_http_server_production_except_qualify` and
`::test_t5_cli_end_to_end_production_except_qualify` (renamed; their successful qualify is now the one
hooked step), and from the dry-run helper, to
`tests/test_t3_rental_day_chain.py::test_production_qualify_on_the_fake_engine` (stage 2).
**Until stage 2 is green, production qualify has no test. No pass-2e image build before then.**

**Image run: faked probes (decided 2026-11-21, review).** In the image T3, exactly two probes are faked:
`nvidia-smi` and `vllm_cli_flags`. The second runs `vllm serve --help=all`, which needs libcuda; it already
failed in the pass-2d Docker-on-Mac preflight. Every other probe is real.
- Justification: the build checks the serving flags statically on `arg_utils.py` / `cli_args.py` (V5-c),
  and the A100 preflight runs the real `--help=all`.
- The image-run evidence must list both faked probes.

## 8. Stage 2 accepted; decisions of 2026-11-21 (review)

Stage 2 accepted at `80af219`. It passed with:
- 5/5 QUALIFIED, C/B upper ≤ 1.0286;
- the serving hash equal to preflight's for all 70 starts;
- no orphan servers;
- fake-server fixes in test code only.

Evidence: `docs/evidence/t3-stage2-qualify-2026-11/`. The 5 runs need not be repeated after the hang fix:
a hung request would have made qualify fail, and all 5 runs qualified.

1. **Failure record carries the overhead numbers** (Category A, diagnostic only; the decision logic is
   unchanged). When qualify fails after the overhead gate ran, `qualification/qualification-failure.json`
   carries:
   - `overhead_thresholds`;
   - `overhead_bounds`: C/B and B/A per model × regime, for latency and makespan, with lower, point and
     upper;
   - `measurements`, the 72 rows.

   stderr lists the bounds under the reasons. Test: `tests/test_qualify_failure_records_bounds.py`.
2. **T3 chain tests are `slow`** (`tests/conftest.py`).
   - They are deselected in routine runs (a bare `pytest` / `pytest tests`) and run when named.
   - `--gate` is mandatory at T8, T9 and before every image build. Under `--gate` they run, and a
     missing prerequisite fails them instead of skipping them. Gate evidence must show them `passed`.
   - The fake service time (20 ms + 1 ms/token) is the measured margin and is not shortened to save time.
   - Test: `tests/test_slow_test_policy.py`.
3. **`FAKED_ON_MAC` is Mac only.** It includes the `/workspace` free-disk probe and the vLLM version. In
   the image run, only `nvidia-smi` and `vllm_cli_flags` are faked (§7). The `/workspace` mount and the
   vLLM version probes run for real there.
4. **Harness venv on the Mac:** uv 0.12.17 instead of 0.6.6 in the image is accepted, because
   `--frozen` installs the lockfile's pinned versions.

## 9. Stage 3 decisions (2026-11-21) and the INTENDED_DEFAULT audit (replaces the recorder)

**Decisions.**
- (a) The Poisson window stays 120 s in T3; there is no overlay for it. In production, a v4 runtime-config
  whose window keys differ from `CalibrationConfig` is refused (fail closed; no measured value changes).
- (b) The fake engine is slower for estimate and collect (about 200 ms + 10 ms/token). Qualify keeps
  20 ms + 1 ms/token. The signed lag limit is untouched. The measured T3 wall time is reported; above
  about 2 h the work stops for review.
- (c) A failed estimate writes `qualification/estimate-failure.json`. It holds:
  - the unresolved capacity report, with R0 and every probe evaluation;
  - the R0 evidence;
  - the models that had already resolved.

  A later successful estimate renames the file. Test: `tests/test_estimate_failure_records_capacity.py`.

**The recorder of section 3 is replaced by this audit** (deviation accepted 2026-11-21). A dynamic
recorder would need about 123 read sites wrapped, and it would not catch a key in the wrong class
anyway. The audit checks every INTENDED_DEFAULT key of the T2 table
(`tests/test_nvidia_config_key_guard.py`) for a second source of the same number.

The audit found one gap in the T2 guard itself: its regex missed a key read on a continued line,
`poisson_window_duration_s` (read first, before `poisson_window_seconds`). The regex now allows
whitespace there, and the key is classified.

| Key | Default | Second source of the same number | Read at | Treatment |
|---|---|---|---|---|
| poisson_window_duration_s | 120 s | `CalibrationConfig.window_seconds` (the pass rule) | nvidia_commands.py:2727 | refused if it differs |
| poisson_window_seconds | 120 s | `CalibrationConfig.window_seconds` | nvidia_commands.py:2728 | refused if it differs |
| poisson_subwindow_seconds | 30 s | `CalibrationConfig.subwindow_seconds` | nvidia_commands.py:2732 | refused if it differs |
| poisson_dispatch_duration_s | = window (120 s) | `CalibrationConfig.window_seconds` | nvidia_commands.py:2741, 2752 | refused if it differs |
| poisson_telemetry_samples | int(window) = 120 | pass rule requires `int(window_seconds)` samples, nvidia_calibration.py:179 | nvidia_commands.py:2784 | refused if it differs |
| overhead_setup_attempts | 20 | `SETUP_REQUESTS_PER_CONDITION`, required by `run_qualification` | nvidia_commands.py:2090 | refused if it differs |
| overhead_measured_attempts | 64 | `MEASURED_REQUESTS_PER_CONDITION`, required by `run_qualification` | nvidia_commands.py:2093 | refused if it differs |
| parity_tolerance_ms | 1e-3 ms | `AdmissionConfig.parity_tolerance_ms`; signed metric-names note | nvidia_commands.py:1091 | refused if it differs |
| r0_concurrency | 16 | `R0_CLOSED_LOOP_CONCURRENCY` = signed `[serving] max_num_seqs` | nvidia_commands.py:2651 | refused if it differs |
| port | 8000 | lifecycle default (nvidia_runtime.py:2935); qualify probes fall back to `:8000` (nvidia_commands.py ~3138) | nvidia_runtime.py:2924 | refused if it differs |
| base_url | absent → `http://127.0.0.1:8000/v1` | the same fallback URL | nvidia_commands.py:670, 721 | refused if it differs |
| generation_contract | `{}` | signed TOML `[generation]` (the backend defaults equal it) | nvidia_commands.py:2104, 2364 | refused unless `{}` |
| host | 127.0.0.1 | none (any other value is already refused) | nvidia_runtime.py:3491 | unchanged |
| gpu_memory_utilization | 0.90 | `[serving]`; any other value is already refused | nvidia_runtime.py:3498 | unchanged |
| condition_urls | absent | none (single-GPU switcher) | nvidia_commands.py:698 | unchanged |
| admission_config | `{}` | built from the keys above; `max_num_seqs` handled by D2 | nvidia_commands.py:1080 | unchanged |
| e0_requests | 4 | none | nvidia_commands.py:2360 | unchanged (see below) |
| state_probe_requests | 2 | none | nvidia_commands.py:2420 | unchanged (see below) |
| r0_warmup_s / r0_window_s | 30 s / 120 s | none (`R0_*` constants are the default only) | nvidia_commands.py:2652–2653 | unchanged; the T3 overlay uses them |
| r0_max_requests | None | none | nvidia_commands.py:2657 | unchanged (see below) |
| poisson_probe_seed | 101 | none (DEADLINE-CAL's 101 at nvidia_calibration.py:1152 is a separate seed) | nvidia_commands.py:2733 | unchanged |
| poisson_probe_requests | built from the workload | none | nvidia_commands.py:2738 | unchanged (see below) |
| deadline_cal_time_scale / allow_compressed_calibration_time | 1.0 / absent | none | nvidia_commands.py:2967–2968 | unchanged (see below) |
| seed / server_seed | absent (no `--seed`) | none | nvidia_runtime.py:3581–3583 | unchanged (see below) |
| default_model | main7b | none (each run sets its model) | nvidia_commands.py:6657 | unchanged |
| upstream_python / python_bin | env `PAPER1_UPSTREAM_PYTHON` | none | nvidia_runtime.py:3410 | unchanged |
| kill / term / port_release timeouts | process stop | none (not a measurement) | nvidia_runtime.py:3067–3139 | unchanged |
| model_asset_root(s) | env first | none | nvidia_runtime.py:3443, 3480 | unchanged |

`nvidia_commands.second_source_values()` is the single list of the refused keys, and T2 classifies
exactly these keys `MUST_EQUAL_SECOND_SOURCE`. Tests: `tests/test_runtime_config_second_sources.py`
and the T2 guard.

**Open for review (not changed):** "see below" marks keys with no second source that can still change
what is measured if they are set in a v4 runtime-config:
- `deadline_cal_time_scale` together with `allow_compressed_calibration_time`, which compress DEADLINE-CAL time;
- `r0_max_requests`, which truncates R0;
- `poisson_probe_requests`, which overrides the offered probe arrivals;
- `seed` / `server_seed`, which add `--seed`;
- `e0_requests` / `state_probe_requests`.

init never writes any of them. Refusing them in v4, as the drain overrides already are, is a separate
decision.

## 10. Decisions of 2026-11-21 (third review) and what was done

1. **On the Mac, T3 stops after qualify.** Estimate → freeze → rehearsal → pilot run only on Linux:
   collect dispatches with `sleep` and has the same lag gate.

   The researcher's condition was measured first, in the amd64 image `ce3c0bb43e47` (Rosetta in the
   Docker VM, kernel 6.12.76-linuxkit). Script: no server; `run_one` sleeps 1.3 s.

   | Where | sleep overshoot p99 | dispatch lag p99 at 6 rps | at 12 rps |
   |---|---|---|---|
   | Mac host (.venv) | 5.0–9.4 ms | 5.2 ms | 5.3 ms |
   | amd64 image | 6.1 ms | 6.4 ms | 6.4 ms |

   The image is above the ≲3 ms condition. The fallback is a native arm64 Linux container with the
   lockfile venv for the stages after qualify. It needs an arm64 Python base image pulled, which is a
   download and waits for approval. The VM's own timer has not been measured natively yet.
2. **Measurement-affecting keys without a second source are refused in a real v4 campaign**
   (`V4_DEFAULT_ONLY_KEYS`, `RUNTIME_CONFIG_MEASUREMENT_KEY_NOT_DEFAULT`):
   - `deadline_cal_time_scale` (1.0) and `allow_compressed_calibration_time` (False);
   - `r0_max_requests` (None);
   - `poisson_probe_requests` (must be absent: the code tests presence);
   - `seed`, `server_seed` (None);
   - `e0_requests` (4), `state_probe_requests` (2).

   T2 classifies exactly these keys `MUST_EQUAL_DEFAULT`.

   **Proposal for `r0_warmup_s` / `r0_window_s`** (the T3 overlay), for review: refuse them too, with
   defaults 30 / 120, and drop the overlay. Estimate now runs only in Linux at full length, and full R0
   costs about 2 min more per model (about 4 min per chain). No test-only path and no seal are then
   needed.

   The alternative, if the overlay must stay: init-campaign records every non-default
   measurement key in `runtime-config.json` under `non_standard_keys`; freeze copies that list into the
   freeze record and the main manifest (inside their digests); the measurement report prints
   "NON-STANDARD CAMPAIGN" with the list. More code, more places to keep in step. Recommended: drop the
   overlay.
3. **NaN digest crash fixed.** `capacity_report_payload` records non-finite probe values as null and
   lists them in `nonfinite_fields`. That key is present only when such a value exists, so finite
   reports keep their digest. `capacity_report_from_dict` maps null back to NaN, so the digest verifies
   on the round trip. Test: a RESOLVED search whose failing probes carry NaN completes, with reason
   `NONFINITE_METRIC`.
4. **`test_a_run_started_under_another_boot…` made deterministic.** The first collect uses a 1e-9 s
   cap: the first budget check is already past it, so no worker starts. This replaces the 0.05 s race.
   - A new assertion proves it: after that collect, every run is `PLANNED_NOT_STARTED`.
   - Before: 3/6 failures with HEAD's src. After: 0/22, eight of those runs under CPU load.
   - No expected value changed.

Signed unconfirmed-stop resolution note pinned 2026-11-21: `docs/decisions/2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md` SHA-256 `2eefff8062bcd974793853ad7ac64eb953c19cfdd160610703a935c74de4e735` (U1–U7).

## 11. Sweep of every config-key read (2026-11-22, review of 772cef2)

The T2 guard (`tests/test_nvidia_config_key_guard.py`) missed a read pattern three times: a key
continued onto the next line, then `_cfg_lookup`. The review asked for one complete sweep:
- every helper that reads keys from a runtime-config or config mapping;
- every dynamic key read.

Method: an AST pass over `src/paper1/nvidia_*.py`, not a regex. It records:
- subscript, `.get` / `.setdefault` / `.pop` and `in` on any name that looks like a config mapping
  (`runtime_cfg*`, `rt_cfg*`, `rcfg`, `rc`, `cfg`, `*_cfg`, `limits`, …);
- helper calls that receive such a name plus string literals.

The tool and its output are in `docs/evidence/config-read-sweep-2026-11-22/`. Raw counts: 81 static
keys (the regex guard sees 91, read under other names); 11 static keys only the AST pass sees;
102 dynamic reads, 36 unique sites.

**Verdict: not clean.** Keys escaped. The fix is structural: an allowlist, described after the tables.

### 11.1 Helpers and aliases that read config keys

| Helper / alias | Keys | Seen by the regex guard? | Status after the fix |
|---|---|---|---|
| `nvidia_calibration._cfg_lookup(runtime_cfg, *keys)`, which also reads a nested `limits` mapping | `request_timeout_s`, `outstanding_cap`, `max_outstanding_requests` | since 772cef2 (`_LOOKUP`) | top level: signed / signed-optional checks; `limits`: refused (allowlist) |
| `_build_admission_config_from_cfg`: `raw_cfg = runtime_cfg["admission_config"]` | nested `clock_domain_id`, `max_num_seqs`, `parity_tolerance_ms`, `upstream_tree_sha256`, `patched_b_tree_sha256`, `patched_c_tree_sha256`, `require_bc_source_identity` | **no**: the nested keys bypassed the signed and second-source checks (`max_num_seqs` 256, `require_bc_source_identity` false) | `admission_config` refused (allowlist) |
| `check_runtime` (preflight): `cfg_hw = runtime_cfg["hardware_expectations"]`, `cfg_ovr = runtime_cfg["hardware_overrides"]` | nested `allow_h100`, `allow_driver_535`, `min_driver_major`, `allowed_gpu_name_substrings` | outer keys yes, but classified NOT_IN_PILOT, which was **wrong**: preflight is on the pilot path, and preflight ran no v4 validation | refused (allowlist); `validate_v4_runtime_config` now also runs in preflight (`PREFLIGHT_RUNTIME_CONFIG_REFUSED`) |
| `_resolve_campaign_toml_and_config`, `_discover_config_dirs`, `_verify_cli_shared_calibration_reuse`: alias `rc` | `campaign_config_path`, `release_path`, `calibration_amendment_receipt`, `hardware_fingerprint`, `target_calibration_fingerprint` | **no** (`rc` was not in the regex) | `campaign_config_path` init-written; the rest refused (allowlist) |
| `_load_open_loop_skeletons_from_workload`: alias `cfg = rt_cfg` | `workload_dir` | **no** | init-written, allowed |
| `nvidia_qualification` `cfg = dict(config)` | `models`, `source_sha256` | not a runtime-config read: the in-process qualification config built by the command | n/a |
| `nvidia_contract._parse_config`: `limits[name]` | TOML `[limits]` fields | TOML parsing (T2 part b) | n/a |

### 11.2 Dynamic key reads (variable or loop key)

| Site | Possible keys | Class before | After the fix |
|---|---|---|---|
| `_resolve_model_base_url`, `_ensure_cli_lifecycle_manager`, `_active_lifecycle_admission_log_path`, the qualify / estimate / collect hook copy | `condition_switch_hook`, `server_switcher`, `lifecycle_manager` | HOOK | refused in a file (allowlist); still accepted as in-process hooks |
| `_resolve_model_base_url`, `_ensure_cli_lifecycle_manager` | `model_base_urls`, `base_urls`, `condition_urls` | `condition_urls` INTENDED_DEFAULT; **two unclassified** | refused (allowlist) |
| `_resolve_source_manifests_from_cfg._load_one` | `a/b/c_source_manifest`, `a/b/c_source_manifest_path`, `condition_a/b/c_source_dir` | ALTERNATIVE / **unclassified**. A runtime-config manifest took precedence over the init-written `source_manifests_path`: a D5 bypass | all refused, `condition_*_source_dir` included. init writes those only with `--condition-*-source`, which the rental guide never passes, but they would replace the D5 manifests with a directory hash |
| `_resolve_admission_log_path`, `_read_condition_b_events_from_disk` | `c_admission_log_dir`, `admission_log_dir`, `b_admission_log_dir`, `c_admission_log_path`, `admission_log_path`, `state_admission_log_path`, `*_by_model` | only `admission_log_dir` init-written; **six unclassified** | all but `admission_log_dir` refused (allowlist) |
| `_load_workload_bundles_and_dir_from_cfg`, `_load_cap_cal_tokenizer_receipt`, `_extract_asset_manifest_config` | `workload_bundles`, `workload_bundles_path`, `workload_dir`, `asset_root` | **three unclassified** | `workload_dir` allowed (init); the rest refused |
| `_verify_cli_shared_calibration_reuse` | `hardware_fingerprint`, `target_calibration_fingerprint` | **unclassified**; they override the target calibration fingerprint | refused (allowlist) |
| preflight probes (`_probe_free_disk_gb`, `capture_runtime`, `check_runtime`, `_probe_running_image_identity`) | `workspace_path`, `proc_mounts_path`, `require_persistent_mount`, `build_receipt_path`, `running_container_image_digest`, `container_release_root`, `require_container_runtime_identity` | unclassified, but already refused at preflight (`_FORBIDDEN_PRODUCTION_PROBE_KEYS`) | refused twice |
| `rehearsal_state` | `completion_target_override`, `attempt_budget_override` | HOOK (v4 refused since §9.3) | unchanged, and refused by the allowlist |
| `validate_v4_runtime_config`, `_second_source_mismatches`, `_signed_optional_mismatches`, `_signed_outstanding_cap`, `_contains_forbidden_probe_overrides` | the classified sets themselves | — | — |
| `_open_file_limit_gate` (`limits[0]`, `limits[1]`) | a (soft, hard) tuple, not a mapping | false positive | — |

### 11.3 The fix: a v4 allowlist (Category A: it refuses configs, it changes no measurement)

- **The rule.** `validate_v4_runtime_config` refuses with `RUNTIME_CONFIG_KEY_NOT_ALLOWED` any key
  outside the union of:
  - `V4_INIT_WRITTEN_KEYS`: exactly what `init-campaign` writes, from prepare-operator-inputs.py
    step 6, without the optional condition source dirs;
  - `V4_REHEARSAL_INIT_KEYS`;
  - the signed keys, `second_source_values()`, `V4_DEFAULT_ONLY_KEYS` and `V4_SIGNED_OPTIONAL_KEYS`,
    each still checked for its value.
- **Order.** The check runs last, so the specific reason codes keep precedence.
- **Why an allowlist.** It makes the regex guard's misses harmless for v4: a key read through any
  pattern, today's or a future one, cannot come from the production runtime-config unless it is on
  the list.
- **Preflight** now runs the same validation.
- **Tests:** `tests/test_v4_runtime_config_allowlist.py`.
  - What init writes passes and lies inside the list; the rehearsal keys pass.
  - Each of the 25 escaped keys above is refused, and so is an unknown key.
  - The specific codes keep precedence.
  - Preflight refuses a config with `hardware_overrides`.
- **T2 guard:** the classification notes for `hardware_*` and `admission_config` are corrected. The
  regex guard stays as documentation of what the code reads.

### 11.4 Not fixed here; for the researcher

1. **Removing `schema_version` disables every v4 check.** `validate_v4_runtime_config` returns
   early unless the file has `schema_version` `paper1-nvidia-runtime-config-v1` and a v4 campaign id.
   This keeps fixtures that write their own config working. A runtime-config without `schema_version`
   in a real v4 campaign directory is therefore not validated. Init always writes it, so this needs a
   deliberate edit, not an accident.
   - Possible fix: in a `nvidia-campaign-v4*` directory, require the schema unless an in-process
     test hook allows its absence.
   - Cost: every fixture that seats a v4 campaign without the schema must set the hook.
2. **Hardware override environment variables.** `PAPER1_ALLOW_H100`, `PAPER1_ALLOW_DRIVER_535`,
   `PAPER1_MIN_DRIVER_MAJOR` and `PAPER1_ALLOWED_GPUS` relax preflight's GPU and driver check.
   - Nothing in the image, `session.env` or the guide sets them.
   - They are not recorded in the preflight report.
   - Possible fix: refuse them for a v4 campaign, or record them in the report.

### 11.5 Review of 7526678 (2026-11-22): the two open items

- **Item 2: done** (Category A).
  - A v4 preflight refuses with `PREFLIGHT_V4_GPU_ENV_OVERRIDE` when any of `PAPER1_ALLOW_H100`,
    `PAPER1_ALLOW_DRIVER_535`, `PAPER1_MIN_DRIVER_MAJOR` or `PAPER1_ALLOWED_GPUS` is set.
  - Every preflight record, OK report and failure record alike, carries `paper1_environment`: the
    `PAPER1_*` variables, with names that look secret masked.
  - Non-v4 campaigns keep the overrides.
  - Tests are in `tests/test_v4_runtime_config_allowlist.py`.
- **Item 1: implemented, measured, held back; reported before the fixture rework, as the review asked.**
  - The change: identify v4 by directory name or campaign id; refuse a v4 runtime-config without
    schema v1 (`RUNTIME_CONFIG_V4_SCHEMA_MISSING`).
  - Run over the v4-related test files, it refuses the setup of **49 tests in 12 files**.
  - Four fixture writers cause this: `v4_pilot_collect_fixtures.seat_and_freeze` and
    `collect_selected`, `_Seeded` in `test_nvidia_v4_freeze_estimate_e2e.py`, and
    `test_nvidia_v4_send_pacing._collect_three_runs`.
  - Adding the schema alone is not enough. With the schema, the full v4 validation applies, and the
    fixtures inject keys the allowlist refuses: `run_ids`, `attempt_budget_override`,
    `completion_target_override`, `a/b/c_source_manifest` and `c_admission_log_path`.
  - Making them production-like means writing the signed keys, the TOML path, a
    `source-manifests.json` and an admission-log dir, and moving the test-only keys into the
    in-process `runtime_hooks["runtime_config"]`.
  - qualify, estimate and collect merge that mapping after validation, but freeze, rehearsal_state
    and the report readers read the file directly. The rework therefore touches the setup of the main
    e2e tests (pilot collect, rehearsal, freeze/estimate, unconfirmed stop).
  - The patch is kept off-tree until the researcher decides.
- **Found on the way:** `run_ids` in a runtime-config restricts which runs collect executes
  (`nvidia_commands.py`, collect). In a v4 production runtime-config it is now refused by the
  allowlist.

### 11.6 Review of 30ed031 (2026-11-22): item 1 on the CLI path; the fixture migration is open

- **Done (Category A).** When `campaign_main` runs without `runtime_hooks`, which is the real CLI, a
  v4 campaign whose runtime-config lacks schema v1 is refused with
  `RUNTIME_CONFIG_V4_SCHEMA_MISSING` (`_cli_v4_schema_gate`).
  - v4 is recognised by directory name or campaign id. Deleting `schema_version` on the pod no
    longer switches the v4 checks off.
  - In-process callers pass hooks and are not judged by this gate, the same pattern as
    `allow_test_overrides`.
  - T3 runs the real CLI, so it exercises the gate.
  - Tests in `tests/test_v4_runtime_config_allowlist.py`: a real CLI subprocess per command
    (preflight, qualify, estimate, collect, status, export) is refused.
- **Open item (after the pilot, before pass 3).** Migrate the v4 fixtures (`seat_and_freeze`,
  `collect_selected`, `_Seeded`, `_collect_three_runs`; 49 tests in 12 files) to a production-like
  runtime-config:
  - schema v1, the signed keys and the TOML path;
  - a real `source-manifests.json` and admission-log dir;
  - the test-only keys (`run_ids`, target overrides, injected manifests, trace path) moved to
    `runtime_hooks["runtime_config"]`.

  Then the e2e tests run with v4 validation on before the FINAL rental.
- **Coverage until then.** The in-process e2e fixtures carry no schema, so the allowlist and the
  signed-value / second-source / default-only checks do not run in the e2e tests. Two things cover
  them:
  - T3, which runs the real CLI on the file init writes;
  - the dedicated tests: `test_v4_runtime_config_allowlist.py`, `test_runtime_config_second_sources.py`
    and `test_nvidia_pass2e_runtime_sources.py`.

## 12. Pass-3 items (recorded 2026-11-24, after T9 on image 2h; `src` frozen for the pilot)

T9 on 2h is GREEN (`docs/evidence/t9-2h-2026-11-23/`, 35df0f9). Image 2h (`66d430de…9c67`, release
`f054e2a9…be2c`) is the rental image, so none of these is fixed before the A100 rental: any `src` change
means a rebuild, T8 and T9. Until pass 3 the operator guide (`2026-11-18-…-operator-guide-plan.md`, block
"Đọc kết quả sau lỗi hoặc resume" above C9) says how to read each case.

| Item | What T9 showed | Pass-3 work (to decide then; none is signed) |
|---|---|---|
| O2 | After a resume, `collect` exits rc 2 `CAMPAIGN_NOT_COMPLETE` whenever any run is `PARTIAL`, though every other run is `COMPLETE` (`nvidia_commands.py`, end of collect) | Intended today. Option: a distinct, documented exit for "finished, with PARTIAL runs" so an operator can tell it from a failure without reading the ledger |
| O3 | A run cut by a `/metrics` fault stays `STARTED` / `in_progress` in the ledger; SIGTERM writes `PARTIAL` at once. The next resume writes `PARTIAL` / `previously_started_unclean_exit` (`nvidia_campaign.py`, resume loop) | Record the cut run's terminal state on the failure path too, so the ledger is final without a resume. Fixture tests of 2026-11-24 (`tests/test_export_refuses_started_run.py`, `tests/test_resume_after_metrics_fault.py`): export refuses this ledger; resume makes it exportable but runs every remaining run; there is no close-out without more runs (a second main authorization is refused as `authorization_sha256 drift`, and resume's first budget check comes before the STARTED run is marked). Option: a `close-out` path that marks STARTED runs and ends the campaign PARTIAL without starting a run |
| O4 | After a `/metrics` fault, stderr says `server stop on exit failed: DrainFailureError …` although `drain_and_stop` had stopped the server (`_stop_owned_cli_servers`) | Reword: say the drain check failed and the server was stopped, or report the stop separately |
| Fixture migration | §11.6 open item: v4 fixtures (`seat_and_freeze`, `collect_selected`, `_Seeded`, `_collect_three_runs`; 49 tests in 12 files) carry no runtime-config schema, so the allowlist and the signed-value checks do not run in the e2e tests | As written in §11.6; before the FINAL rental |

Fixed now, outside the image: O5 (`tests/t3_fake_vllm/t9_post_checks.py` calls the venv's `paper1ctl`;
`tests/test_t9_post_checks_paper1ctl.py`). O1 (stale `C0_RELEASE` pin in guide C8R7) was fixed in 35df0f9.
