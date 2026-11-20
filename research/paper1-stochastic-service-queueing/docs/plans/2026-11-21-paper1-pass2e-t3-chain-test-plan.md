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
