# Paper 1, campaign v4: read vLLM 0.25.0's real per-request metric names (pass 2e). Note for signing

Status: **SIGNED 2026-11-21** — "Ký M1, M2, M3, M4, M5 — Nguyen Quang Tuan (quangtuanitmo18), 2026-11-21"
(researcher, in chat; M4 wording amended at his request before recording). The signed text is this file
at the commit that records the signature; its SHA-256 is pinned in that commit message and in the T3
plan. Any later change is an appended amendment.
Found: 2026-11-21 while checking the three admission-trace rules for T3
(`docs/plans/2026-11-21-paper1-pass2e-t3-chain-test-plan.md` §7). The harness↔vLLM contract
inventory (T12) is a separate table; this note covers only the timing metrics.

## The defect (verified by running)

- vLLM 0.25.0 reports per-request timing as `queue_time_ms`, `time_to_first_token_ms`,
  `generation_time_ms`, `mean_itl_ms` and `tokens_per_second` (`PerRequestTimingMetrics`, image file
  `vllm/entrypoints/openai/engine/protocol.py:118-123`). In streaming mode they ride on a separate
  final usage chunk with `choices: []` (`inputs/upstream/…/chat_completion/serving.py:765-790`).
- `paper1.nvidia_runtime._extract_api_durations` (`:4248-4295`) does not look for those names. It tries a
  chain of other names instead: `api_queue_ms`/`queue_ms`, `api_ttft_after_schedule_ms`/`ttft_after_schedule_ms`,
  `api_decode_ms`/`decode_ms`, and some second-valued names.
- Fed the real fields, it returns `(None, None, None, None)`; fed the dry-run's invented names, it
  returns the values (run 2026-11-21).
- The dry-run harness, the tests and the T3 stage-1 fake all used the invented names, so no test
  saw it. The A100 attempts stopped before any real row was validated.

**Effect on a real pod run.** The function has 7 call sites. All three stages that read engine
timing would fail:

| Stage | What fails |
|---|---|
| qualify (state probe) and collect (every condition-C row) | `validate_admission_trace` adds `API_DURATION_MISSING` (`vllm_admission.py:3942`), so admission validation fails; each collect run ends `ADMISSION_TRACE_INVALID` |
| estimate (DEADLINE-CAL) | every row lacks valid engine phases, so it is marked `missing_engine_telemetry` and `run_deadline_calibration` fails closed (methodology D5, `docs/decisions/2026-11-01-paper1-methodology-revisions.md` line 29; `nvidia_commands.py:2954-2975`) |

## What the API durations are for (unchanged)

- **W and S are taken from the admission trace**, not from the API. W = first schedule − queued and
  S = output envelope − first schedule, from native engine timestamps (`vllm_admission.py`,
  `RequestLifecycle` built around `:3880-3945`).
- The API durations are only:
  - **the parity cross-check:** trace W must equal `api_queue_ms`, and trace S must equal
    `api_ttft_after_schedule_ms + api_decode_ms`, within `parity_tolerance_ms` (`:3925-3942`);
  - **DEADLINE-CAL's `engine_total_ms`:** the sum of the three (methodology D5).
- This note restores what the signed design intended to read. It changes no estimator, split,
  threshold or target, and not the source of W or S.

## Mapping (meaning checked in vLLM 0.25.0)

| Harness field | vLLM 0.25.0 field | Meaning in vLLM (file:line) | Same meaning as the signed design? |
|---|---|---|---|
| `api_queue_ms` | `queue_time_ms` | `(scheduled_ts − queued_ts)·1000`, where `queued_ts` = QUEUED event and `scheduled_ts` = **first** SCHEDULED event (image `entrypoints/generate/base/serving.py:80-81`; `U/v1/metrics/stats.py:418-422`) | yes: queue wait up to first admission |
| `api_ttft_after_schedule_ms` | `time_to_first_token_ms` | `(first_token_ts − scheduled_ts)·1000`, i.e. **from first schedule, not from arrival** (`serving.py:74-75`; `stats.py:397`) | yes: the name in the harness says "after schedule" |
| `api_decode_ms` | `generation_time_ms` | `(last_token_ts − first_token_ts)·1000` (`serving.py:77-78`; `stats.py:402`) | yes |
| (tpot, reported) | `mean_itl_ms` | `decode_time / (tokens − 1)·1000` (`serving.py:83-85`) | already read under this name by `paper1.telemetry` |

So `api_ttft_after_schedule_ms + api_decode_ms` equals `last_token_ts − scheduled_ts`.
`last_token_ts` is the engine-core output envelope timestamp (`stats.py:402` ← `async_llm.py:676` ←
`EngineCoreOutputs.__post_init__`, image `v1/engine/__init__.py:244-246`). That is the same object
the patch's completion hook stamps into the trace (patch hunk `@@ -1821`).

## Rounding (checked; no tolerance change)

- vLLM does not round these fields. `build_per_request_timing_metrics` returns plain float64
  products (`serving.py:63-91`), and the pydantic model has no rounding or float serializer
  (`protocol.py:28-30`, `extra="allow"`). Python's JSON float repr is round-trip exact.
- The T12 inventory (`docs/evidence/harness-vllm-contract-2026-11/`) found no loss on the
  engine-core → frontend path. Timestamps travel as float64 via msgspec; that msgspec does not round
  is inferred, not read in file.
- Worst case, with timestamps of about 2.4·10⁵ s (the attempt-3 host):

| Error source | Size |
|---|---|
| float64 spacing near 2.4·10⁵ s | ≈ 2.9·10⁻¹¹ s |
| API side: each `*_ms` difference | error < 10⁻⁷ ms |
| API side: sum of two values | error < 2·10⁻⁷ ms |
| trace side: `round(ts·10⁹)` per stamp | ≤ 0.5 ns |
| trace side: W or S (difference of two stamps) | ≤ 1 ns = 10⁻⁶ ms |
| **total worst-case mismatch** | **≈ 1.2·10⁻⁶ ms** |

  The tolerance is 10⁻³ ms, about 800 times larger, so it is **kept**. No spurious
  `NATIVE_PARITY_MISMATCH` is expected from rounding.
- The attempt-3 evidence holds no raw usage chunks (the E0 responses were not persisted), so no
  numeric check on real chunks was possible. T3, on the Mac and in the image, has no GPU and still
  uses the fake server, so it checks the **format** only, not real numbers. Real-data parity is first
  exercised by the **state probe of the first qualify on the pod**. A mismatch there fails early, with
  a T11 reason line, after a few minutes of rental.

## Decisions (to sign or change)

- **M1.** The harness reads `queue_time_ms`, `time_to_first_token_ms` and `generation_time_ms` from
  the response's `metrics` object, as `api_queue_ms`, `api_ttft_after_schedule_ms` and
  `api_decode_ms`.
- **M2.** Production accepts **only** these real 0.25.0 names. The multi-name fallback chain is
  removed from every production call site; it is what hid this defect.
  - A missing or non-finite field fails closed, exactly as a missing duration does today:
    `API_DURATION_MISSING` in admission validation, `missing_engine_telemetry` in DEADLINE-CAL.
  - The invented `e2e_latency_ms`, `response_id`, `engine_request_id` and `waiting` keys inside
    `metrics` are no longer read; vLLM never sends them (T12). The client wall time, the chunk `id` and
    the admission join already supply them.
  - On the pod, event `request_id` is always `None`, because the engine runs in its own process.
    Linking is by `external_request_id` = `chatcmpl-<request_id>`, filled offline by the join; this was
    checked on the attempt-3 trace.
- **M3.** The dry-run harness, the test fixtures and the T3 fake server emit the real format: real
  names on a final usage chunk with `choices: []`, and no invented fields. The fake server also stops
  calling `register_client_mapping`, so its events carry `request_id: None` as on the pod. In the image, T3
  validates the fake's chunks with vLLM 0.25.0's own pydantic models.
- **M4.** `parity_tolerance_ms` stays 10⁻³ ms (arithmetic above). Real-data parity is first
  exercised by the state probe of the first qualify on the pod; T3 checks the format only.
- **M5.** A guard test pins the three names to the vLLM 0.25.0 field set. If the pinned vLLM changes,
  the test fails until this mapping is reviewed.

## Sign-off

- [x] M1   - [x] M2   - [x] M3   - [x] M4 (wording amended)   - [x] M5

Signed by: Nguyen Quang Tuan (quangtuanitmo18) Date: 2026-11-21 (in chat: "Ký M1, M2, M3, M4, M5 —
Nguyen Quang Tuan (quangtuanitmo18), 2026-11-21").
