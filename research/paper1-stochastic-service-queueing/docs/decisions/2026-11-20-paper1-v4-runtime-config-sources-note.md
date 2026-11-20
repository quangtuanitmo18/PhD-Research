# Paper 1, campaign v4: where runtime values come from (pass 2e). Note for signing

Status: **DRAFT, not signed.** Nothing in this note is implemented before the researcher signs it.
Evidence: `docs/evidence/stage-c-attempt3-2026-11/` (qualify failed twice on the A100; pod terminated).
Inventory: `docs/plans/2026-11-20-paper1-pass2e-runtime-config-plan.md` §2.

## Why a note is needed

On the pod, the harness takes several measurement-relevant values from `manifest/runtime-config.json`.
`init-campaign` never writes those keys, so the code falls back to built-in defaults. Some defaults
**differ from the signed `configs/nvidia-campaign-v4-pilot.toml`**. Others **silently switch off a
check**. Two keys crash. Every item below changes what is measured or checked, so it falls under
guardrail 5 (Category B) even when the change only restores the signed value.

All findings come from reading the code: a subagent traced it and I spot-checked the lines listed.
Only the two crashes were observed on the pod.

| # | Value | Now (production path) | Signed TOML | Effect |
|---|---|---|---|---|
| R1 | `clock_domain_id` | absent, so qualify and collect **crash** (`nvidia_commands.py:1889`, `2212`, `877`) | not defined | blocks qualify and collect |
| R2 | `client_clock_domain_id` | absent, so the client↔engine same-clock check is **skipped** (`vllm_admission.py:3318-3326`) | not defined | a measurement-origin check never runs |
| R3 | `request_timeout_s` | qualify 15 s (`nvidia_commands.py:1900`, `2166`, `2226`); collect's stream socket **30 s** (`6314`) | `[limits] request_timeout_s = 300` | in a queued cell, a request with TTFT over 30 s is cut off by the client. That turns into a censored or failed attempt that the signed config would have measured (Gap 1 area). Estimate already uses 300 |
| R4 | drain timeouts | lifecycle 30 s (`nvidia_runtime.py:3155`); R0, Poisson and DEADLINE-CAL drain checks 10 s (`nvidia_commands.py:2482`, `2633`, `2784`) | `[limits] drain_timeout_s = 300` | a slow drain fails a stage that the signed limit would allow |
| R5 | `AdmissionConfig.max_num_seqs` | 256 (`nvidia_commands.py:882`) | `[serving] max_num_seqs = 16`; the server is launched with 16 | the admission-trace running-set bound is checked against 256, so it is far looser than the engine's real bound |
| R6 | post-launch serving-config hash | `expected_serving_config_sha256` / `preflight_report` absent, so the check is **skipped** (`nvidia_runtime.py:3607-3618`) | n/a | nothing confirms that the server started by qualify or collect has the serving config preflight saw |
| R7 | `hourly_rate_usd` | the signed authorization has no such field, so the code uses 1.99 (`nvidia_commands.py:3167`, `3652`, `3976`; `nvidia_campaign.py:608`) | n/a | the signed USD cap understates spend by about 9 % at 2.19 USD/h |
| R8 | A/B/C source manifests | written by init only when flags are given; the guide gave none, so qualify **crashed** | n/a | blocks qualify. Attempt 3 fixed it by hand (the pod's `c6-source-manifests.py`) |

Values that match the TOML and need no decision: the generation contract (code defaults equal
`[generation]`); the serving flags (hardcoded in the launch command at `nvidia_runtime.py:3519-3551`,
equal to `[serving]`); `gpu_memory_utilization` 0.90; and estimate's `request_timeout_s` and `outstanding_cap`
(taken from the TOML).

## Proposed decisions (to sign or change)

- **D1 (R1, R2).** Clock-domain identity:
  - `init-campaign` writes `clock_domain_id = "paper1-host-monotonic"` and `client_clock_domain_id`
    with the same value.
  - The lifecycle manager exports `PAPER1_CLOCK_DOMAIN_ID` with that value to every vLLM it starts, so
    the patched engine stamps the same id instead of its built-in default `mono-node-01`.
  - Each run records the kernel `boot_id` beside it, for audit.
  - Reason: client and engine timestamps are compared only within a run, on one host and one boot,
    so a fixed label is truthful. A boot-scoped label would make a pod restart block the rest of a
    15-hour collect without adding comparability.
  - The same-clock check (R2) then runs instead of being skipped.
  - *Alternative D1-B:* a boot-scoped id (`boot_id`), which fails closed after any pod restart.
- **D2 (R3, R4, R5).** Values from the signed TOML only:
  - qualify and collect take `request_timeout_s` from `[limits]`;
  - every drain wait takes `drain_timeout_s` from `[limits]`;
  - `AdmissionConfig.max_num_seqs` takes its value from `[serving]`.
  - A runtime-config value for these keys is refused unless it equals the TOML value. The code
    defaults (15, 30, 10, 256) are removed from the production path.
- **D3 (R6).** qualify and collect load `qualification/preflight-report.json` and require each
  started server's observed serving-config hash to equal the preflight evidence. The run fails
  closed on a mismatch or on a missing report.
- **D4 (R7).** `stage` requires `--hourly-rate-usd`. The value goes into the authorization request
  that the researcher signs, and the harness refuses an authorization without it. For rental 1 the
  value is 2.19, the pod's price.
- **D5 (R8).** `init-campaign` derives the A/B/C source manifests itself, by the rule used by hand
  in attempt 3:
  - A = the 24 `vllm/` files of the pinned upstream subset in the image, each checked against
    manifest `e3277fa3…`;
  - B = C = the same paths in the installed, patched vLLM;
  - init fails closed if A equals B or if a file is missing.
  - Explicit flags stay for tests.
- **Not changed:** the vLLM server seed (no `--seed` flag; greedy decoding at temperature 0); the
  generation contract; the serving flags; estimators, splits, thresholds and targets.

## Sign-off

- [ ] D1   - [ ] D1-B instead   - [ ] D2   - [ ] D3   - [ ] D4   - [ ] D5

Signed by: ____________________ Date: __________
