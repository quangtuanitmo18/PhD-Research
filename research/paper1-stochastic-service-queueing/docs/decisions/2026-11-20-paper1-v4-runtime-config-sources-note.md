# Paper 1, campaign v4: where runtime values come from (pass 2e). Note for signing

Status: **SIGNED 2026-11-20** — "Ký D1, D2, D3, D4, D4b, D5 — Nguyen Quang Tuan (quangtuanitmo18), 2026-11-20" (researcher, in chat). Signed text = this file at the commit that records the signature; its SHA-256 is pinned in that commit message and in `docs/plans/2026-11-20-paper1-pass2e-runtime-config-plan.md`. Drafted and amended twice on 2026-11-20 after reviews relayed by the researcher. Implementation: pass 2e (T1, T5, T6; T3 checks it). Any later change is an appended amendment, never an edit of this text.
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

**No measured data exists yet,** so changing these values invalidates no evidence. The hand-made source
manifest and the qualification outputs of attempt 3 are **not evidence**. The next rental starts a
fresh campaign.

| # | Value | Now (production path) | Signed TOML | Effect |
|---|---|---|---|---|
| R1 | `clock_domain_id` | absent, so qualify and collect **crash** (`nvidia_commands.py:1889`, `2212`, `877`) | not defined | blocks qualify and collect |
| R2 | `client_clock_domain_id` | absent, so the client↔engine same-clock check is **skipped** (`vllm_admission.py:3318-3326`) | not defined | a measurement-origin check never runs |
| R3 | request timeouts | two layers, see "Timeout semantics" below. Backend inactivity timeout: qualify 15 s (`nvidia_commands.py:1900`, `2166`, `2226`), collect **30 s** (`6314`). Total per-attempt deadline in collect: 300 s from the TOML (`nvidia_contract.py:1554` → `nvidia_runtime.py:6379`) | `[limits] request_timeout_s = 300` | in collect the 30 s inactivity layer fires first. A request that waits more than 30 s for its first byte (a queued request at ρ 0.92) ends as `TIMED_OUT`, the same status as the 300 s deadline |
| R4 | drain timeouts | lifecycle 30 s (`nvidia_runtime.py:3155`); R0, Poisson and DEADLINE-CAL drain checks 10 s (`nvidia_commands.py:2482`, `2633`, `2784`) | `[limits] drain_timeout_s = 300` | a slow drain fails a stage that the signed limit would allow |
| R5 | `AdmissionConfig.max_num_seqs` | 256 (`nvidia_commands.py:882`) | `[serving] max_num_seqs = 16`; the server is launched with 16 | the admission-trace running-set bound is checked against 256, so it is far looser than the engine's real bound |
| R6 | post-launch serving-config hash | `expected_serving_config_sha256` / `preflight_report` absent, so the check is **skipped** (`nvidia_runtime.py:3607-3618`) | n/a | nothing confirms that the server started by qualify or collect has the serving config preflight saw |
| R7 | `hourly_rate_usd` | the signed authorization has no such field, so the code uses 1.99 (`nvidia_commands.py:3167`, `3652`, `3976`; `nvidia_campaign.py:608`) | n/a | the signed USD cap understates spend by about 9 % at 2.19 USD/h |
| R8 | A/B/C source manifests | written by init only when flags are given; the guide gave none, so qualify **crashed** | n/a | blocks qualify. Attempt 3 fixed it by hand (not evidence) |

Values that match the TOML and need no decision: the generation contract (code defaults equal
`[generation]`); the serving flags (hardcoded in the launch command at `nvidia_runtime.py:3519-3551`,
equal to `[serving]`); `gpu_memory_utilization` 0.90; and estimate's `request_timeout_s` and `outstanding_cap`
(taken from the TOML).

`rent_ready` is false at preflight because it also requires `release.image_pull_verified_by_provider`
(`nvidia_qualification.py:2546`). **No later step gates on either field.** They are only written into
the report and parsed back (`nvidia_qualification.py:3136`, `3158`, `3266`). They are information
only, and no guide step is added for them.

### Timeout semantics (read from the code)

There are two layers today:

- **Total deadline per attempt.** In collect, `asyncio.wait_for(generate(spec), timeout=remaining)`
  (`nvidia_runtime.py:6379`). The remaining time comes from `RunSpec.timeout_s`, which is the TOML's
  `[limits] request_timeout_s` (`nvidia_contract.py:1554`). This is the meaning of the signed 300 s.
- **Inactivity timeout of the stream backend.** `OpenAIStreamingBackend.timeout_s` is the urllib socket
  timeout (`openai_stream.py:388`, `626`). It applies to the connect and to **each blocking read**, so
  it is a per-read inactivity limit, not a total.

Both layers end the attempt with the same status `TIMED_OUT`.

## Proposed decisions (to sign or change)

- **D1 (R1, R2).** Clock-domain identity, with a fixed label:
  - `init-campaign` writes `clock_domain_id = "paper1-host-monotonic"` and `client_clock_domain_id`
    with the same value.
  - The lifecycle manager exports `PAPER1_CLOCK_DOMAIN_ID` with that value to every vLLM it starts, so
    the patched engine stamps the same id instead of its built-in default `mono-node-01`.
  - The same-clock check (R2) then runs instead of being skipped.
  - **Boot check per run:** the kernel `boot_id` (`/proc/sys/kernel/random/boot_id`) is read at run
    start and at run end and recorded in the bundle. If the two differ, the run fails closed (status
    FAILED, reason `BOOT_ID_CHANGED`). Client and engine timestamps are thus compared only within one
    boot. A pod restart loses only the run in progress; the rest of the campaign is not blocked.
  - **On resume after a pod restart** the harness process that would run the end check is gone, so
    the check moves to resume: a run whose recorded start `boot_id` differs from the current
    `boot_id` is marked FAILED (`BOOT_ID_CHANGED`) and is not resumed. It is **never re-run**
    (the runner rule that PARTIAL and FAILED runs are not rerun). The measurement report lists it
    as a gap in the data.
  - D1-B (a boot-scoped label for the whole campaign) is **not** adopted.
- **D2 (R3, R4, R5).** Values from the signed TOML only:
  - the total per-attempt deadline stays `[limits] request_timeout_s` (300 s) in qualify and collect;
  - the stream backend's inactivity timeout is set to the **same** value, so it can never fire before
    the total deadline. The two layers then share the TOML's meaning (at most 300 s per attempt);
  - every drain wait takes `[limits] drain_timeout_s`;
  - `AdmissionConfig.max_num_seqs` takes its value from `[serving] max_num_seqs`;
  - a runtime-config value for these keys is refused unless it equals the TOML value;
  - the code defaults (15, 30, 10, 256) are removed from the production path;
  - **Report:** the pilot measurement report counts `TIMED_OUT` attempts per cell and says which layer
    fired. The expected count is 0 (`output_max_tokens` is at most 512). Any timed-out attempt is
    reported as censored at the deadline, never dropped.
  - **If any pilot cell has `TIMED_OUT` > 0**, the signed analysis has no path for censored
    service times yet: their treatment in the analysis is decided in writing **before the
    sample-size record is signed**. There is no automatic handling in code.
- **D3 (R6).** qualify and collect load `qualification/preflight-report.json` and require each
  started server's observed serving-config hash to equal the preflight evidence. The run fails
  closed on a mismatch or on a missing report.
  - Interaction with D1: if the serving-config hash covers environment variables, exporting
    `PAPER1_CLOCK_DOMAIN_ID` could make the started server's hash differ from preflight's.
    T3 checks that the two hashes are identical with the variable exported.
- **D4 (R7).** `stage` requires `--hourly-rate-usd`. The value goes into the authorization request
  that the researcher signs, and the harness refuses an authorization without it. The value is the
  pod's **listed price at creation**, read from the RunPod API or console. It is recorded in the
  rental log and declared at `stage`. Prices can change between rentals, so no rate is written
  into code or into this note.
- **D4b (new; changes a signed cap in `docs/plans/2026-11-17-paper1-pilot-v4-rental1-request.md`).**
  - The problem: at 2.19 USD/h, the collect cap of 50 USD binds after about 22.8 h, before the
    86 400 s time cap. The pre-C9 rule (projected time ≤ 70 % of the cap) then allows about 16 h,
    against about 15 h projected.
  - The change: **the collect USD cap rises from 50 to 55 USD**, so the time cap binds
    (24 h × 2.19 ≈ 52.6 USD).
  - The whole-rental cap of 36 h / 85 USD is unchanged (36 h × 2.19 ≈ 78.8 USD).
  - The pre-C9 check uses `min(max_seconds, max_usd / hourly_rate_usd)` as the effective cap.
  - Implemented as an **amendment line appended** to
    `docs/plans/2026-11-17-paper1-pilot-v4-rental1-request.md`; its old text is not edited.
  - Check of the stage caps: qualify 5 + estimate 10 + collect 55 + rehearsal 2 = 72 USD, under the
    85 USD whole-rental cap. The margin is thin (70 % of 24 h = 16.8 h against about 15 h
    projected); the rule "over the limit → stop and ask" covers it.
- **D5 (R8).** `init-campaign` derives the A/B/C source manifests itself:
  - A = the 24 `vllm/` files of the pinned upstream subset in the image, each checked against
    manifest `e3277fa3…`;
  - B = C = the same paths in the installed, patched vLLM;
  - the set of paths where A and B differ must equal **exactly**
    `{vllm/v1/core/sched/scheduler.py, vllm/v1/request.py}`, the two files the admission patch
    touches. Any other set (more, fewer or different) is refused, as is a missing file;
  - explicit flags stay for tests and are held to the same exact-set rule.
- **Not changed:** the vLLM server seed (no `--seed` flag; greedy decoding at temperature 0); the
  generation contract; the serving flags; estimators, splits, thresholds and targets.

## Sign-off

- [x] D1 (fixed label + per-run boot check, incl. the resume rule)   - [x] D2 (incl. timeout semantics, report and the TIMED_OUT rule)   - [x] D3
- [x] D4 (listed price at creation)   - [x] D4b (collect cap 55 USD)   - [x] D5 (exact diff set)

Signed by: Nguyen Quang Tuan (quangtuanitmo18) Date: 2026-11-20 (in chat: "Ký D1, D2, D3, D4, D4b, D5 —
Nguyen Quang Tuan (quangtuanitmo18), 2026-11-20").
