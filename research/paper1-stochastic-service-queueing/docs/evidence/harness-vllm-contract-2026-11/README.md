# T12: harness ↔ vLLM 0.25.0 contract inventory (2026-11-21)

Read-only audit. Sources:
- the pinned upstream subset `inputs/upstream/vllm-0.25.0-702f4814-source/vllm/` (V/);
- files outside the subset, read from the local pass-2d image `ce3c0bb43e47` with
  `docker run --rm --network none --entrypoint cat` (S/). No pull, no build, no network.

The audit was done by a subagent; the spot-checks below were re-run by hand. Claims are "read in file"
unless marked "inferred". No code was changed.

| Item | Harness read site | vLLM 0.25.0 definition | Matches? |
|---|---|---|---|
| per-request timing keys | nvidia_runtime.py:4275-4283 | S/entrypoints/openai/engine/protocol.py:118-123; S/entrypoints/generate/base/serving.py:46-98 | **NO**: metric-names note |
| seconds-unit fallbacks (`queue_time`, `prefill_time`, `decode_time`, `inference_time`) | nvidia_runtime.py:4275-4293 | internal `FinishedRequestStats` (V/v1/metrics/stats.py:437-452); never sent over HTTP | **NO**: dead code; removed by note M2 |
| `engine_request_id` inside `metrics` | nvidia_runtime.py:4627, 7090-7093 | not a `PerRequestTimingMetrics` field; the engine id `chatcmpl-<hdr>-<8 chars>` stays in the server | **NO**: harmless (see 1) |
| `raw_metrics["waiting"]` as queue depth | nvidia_runtime.py:6465-6466 | not emitted | **NO**: minor; default kept |
| metrics on the final chunk (`choices: []`, `usage`, `metrics`, `exclude_none`) | openai_stream.py:98-105, 601-608 | V/entrypoints/openai/chat_completion/serving.py:765-787 | YES |
| metrics only with `--enable-per-request-metrics` and n = 1 | nvidia_runtime.py launch flags; openai_stream.py:453 | serving.py:766-769 | YES |
| final usage chunk is the last data line before `[DONE]` | openai_stream.py:419-424 | serving.py:748-789, 822 | YES |
| `usage.prompt_tokens` / `completion_tokens` / `total_tokens` | openai_stream.py:83-90 | serving.py:750-754 | YES |
| `finish_reason` values | openai_stream.py:258-260 | serving.py:697-704; V/v1/engine/__init__.py:30 | YES |
| role-only first chunk ignored for first token | openai_stream.py:262 | serving.py:495-505 | YES |
| error raised during the stream | openai_stream.py:302-320 | serving.py:815-822 (HTTP 200, `data: {"error":…}`, `[DONE]`) | **NO**: minor; recorded as missing usage instead of server error |
| `X-Request-Id` header becomes the response id `chatcmpl-<hdr>` | openai_stream.py:466-497 | V/entrypoints/serve/engine/serving.py:117-126 (checked by hand); chat serving.py:272-274, 777 | YES |
| request body (`ignore_eos`, `min_tokens`, `top_k`, `repetition_penalty`, `seed`, `stream_options.include_usage`, `max_tokens`, `n`, `top_p`, penalties) | openai_stream.py:435-464 | V/…/chat_completion/protocol.py:196-257 | YES |
| `min_tokens` > a clipped `max_tokens` | openai_stream.py:438, 451 | api_utils.py:189-206 | no risk: largest cell is 4 608 tokens (P05); the workload builder refuses anything over `max_model_len` (nvidia_workload.py:1445, 3760) |
| `model` = `--served-model-name` | launch flags; nvidia_commands.py:2035 | engine arg_utils | YES |
| `/health` (200; 503 when the engine is dead) | nvidia_runtime.py:2586-2598 | S/…/instrumentator/health.py | YES |
| `vllm:num_requests_running`, `vllm:num_requests_waiting` (labels `model_name`, `engine`) | nvidia_runtime.py:2631-2646; nvidia_commands.py:879-917 | S/v1/metrics/loggers.py:431-473, 1072-1079 | YES (waiting includes skipped-waiting) |
| `vllm:kv_cache_usage_perc` (fraction 0–1) | nvidia_commands.py KV sampler | S/v1/metrics/loggers.py:524-531, 1086 | YES |
| CLI flags | nvidia_runtime.py:3553-3577 | S/engine/arg_utils.py | YES |
| collector reads `request_id`, `client_index`, `events[].type.name`/`.timestamp`, `status.name`, `is_finished()`, `get_finished_reason()`, `EngineCoreOutputs.timestamp` | vllm_admission.py:2146-2370, 2881-2888 | V/v1/request.py; V/v1/engine/__init__.py:148-172, 234, 246-248 | YES |
| `external_req_id` on the engine Request | vllm_admission.py:2146, 2213, 2299 | added by the admission patch | YES (patched) |
| scheduler fields passed by the patch hooks | patch hunks | V/v1/core/sched/scheduler.py:181-193, 430, 1140, 1560-1561 | YES |
| vLLM log lines | captured to a file, never parsed | — | YES |

**Notes.**
1. **Event `request_id` is always `None` on the pod** (checked by hand on the attempt-3 A100 trace: all
   events have `request_id: null`). The engine runs in its own process, so the frontend's client
   mapping never reaches the collector. Linking rests on `external_request_id == response_id ==
   chatcmpl-<request_id>`, and the offline admission join fills `engine_request_id` and `request_id`
   (nvidia_runtime.py:4822-4853). That path works.
   - Consequence for T3: the fake server must **not** call `register_client_mapping`. It currently does
     (stage 1), which makes it tidier than the real engine; to be fixed.
2. **Precision:**
   - no rounding in `build_per_request_timing_metrics` (read in file);
   - timestamps cross engine-core → frontend as float64 via msgspec (inferred: msgspec does not round);
   - pydantic writes the shortest round-trip float repr (inferred).
   - No loss is expected; T3 in the image checks the numbers on the real format.
3. **Mid-stream error:** a server error after HTTP 200 is recorded as FAILED with the wrong error type
   (missing usage instead of a server error). The run outcome is unchanged. It is listed for a later
   cleanup; it is not a measurement issue.
