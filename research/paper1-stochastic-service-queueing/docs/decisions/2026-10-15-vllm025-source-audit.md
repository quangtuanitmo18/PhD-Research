# vLLM 0.25.0: admission instrumentation source audit

Status: source-inspection evidence and implementation constraints; **not runtime qualification**.
Scope: Task 3 of the NVIDIA rental implementation plan. No GPU run or vendor-code execution.

## Source anchor

Repository: https://github.com/vllm-project/vllm

Tag `v0.25.0`, commit `702f4814fe54fabff350d43cb753ae3e47c0c276`.
Retained subset: `inputs/upstream/vllm-0.25.0-702f4814-source/`.
Manifest SHA-256: `e3277fa307b2155c6925624b763783957b0003a807a2d07b8e360026d2339d4d`.
The 26 files total 552575 bytes. Each file is bound by size, SHA-256 and Git blob ID.
This is a partial source bundle, not a complete installable runtime or image attestation.
Line references below are to the pristine retained files, not a patched checkout.

## Observed boundaries

| Concern | Pinned source | Consequence |
|---|---|---|
| Client identity | `entrypoints/serve/engine/serving.py:117`; `entrypoints/openai/chat_completion/serving.py:272` | The API uses `X-Request-Id` and creates a chat response ID. Record the actual response ID; the MLX-specific header is not this bridge. |
| Engine identity | `v1/engine/input_processor.py:223` | `external_req_id` retains the API ID before a random suffix is added to the internal ID. Preserve both explicitly; never split strings to infer identity or disable randomization. |
| Mapping loss | `v1/request.py:198` | Conversion to scheduler Request does not pass `external_req_id`. A patch must preserve this mapping at the conversion boundary or an equivalent explicit sidecar. |
| Native schedule time | `v1/core/sched/scheduler.py:430,972` | The shared native SCHEDULED timestamp is taken before the scheduling loop. A fresh timestamp at a post-decision logger hook is not interchangeable with it. |
| State snapshot | `v1/core/sched/scheduler.py:1014,1027,1131,2008` | Capture running plus waiting/skipped-waiting after the joint decision. Running may include requests not receiving tokens in this iteration. Token-active batch size is not C_adm. |
| Readmission | `v1/core/sched/scheduler.py:1047,1140` | Resumed requests may be merged into the new-request list. First-admission tracking must survive preemption and must not rely only on that list's name. |
| Natural finish | `v1/core/sched/scheduler.py:1711,1760,1821` | Freeing a request precedes removal from running and creation of the output envelope. A terminal snapshot at `_free_request` can still contain the finished request in running. |
| Native last-token clock | `v1/engine/__init__.py:220,247`; `v1/metrics/stats.py:356,397,402,440` | Prefill/decode/inference durations use the output envelope's monotonic timestamp. This is not the frontend E2E latency endpoint. Substituting logger time would change the endpoint. |
| Frontend E2E clock | `v1/metrics/stats.py:325,349,428` | E2E latency uses frontend wall-clock iteration time minus frontend arrival. It must not be equated with engine T=W+S or mixed with engine monotonic times. |
| Native event availability | `v1/core/sched/scheduler.py:969,2033` | QUEUED/SCHEDULED events require log_stats. The frozen runbook requires statistics enabled; absent native evidence blocks parity qualification, with no replacement timestamp. |
| Cancellation | `v1/core/sched/scheduler.py:2036` | External finish removes sets before freeing. Cancellation and successful completion therefore need distinct handling; a cancelled request must not acquire a successful-duration observation. |

## Constraints for the collector implementation

1. Keep native timing and state-observation time distinct. Preserve the native first SCHEDULED time for duration parity, while associating first admission with the post-decision state. Document this as scheduler residence time, not physical GPU execution onset.
2. For completed requests, reuse the actual native QUEUED/SCHEDULED and output-envelope times when testing parity with queue/prefill/decode/inference durations. Engine T=W+S is not frontend E2E latency. Require log_stats as already specified by the frozen runbook; disabled or missing native events block qualification. Do not make an independently sampled logger timestamp look equivalent through a loose tolerance. Any float-to-nanosecond conversion tolerance must cover only conversion/serialization precision.
3. Record one decision identity and shared post-state for simultaneous admissions. Include the tagged request in C_adm, all remaining waiting/skipped requests in Q_adm, and reject inconsistent memberships.
4. Maintain an explicit harness-to-response-to-internal-ID chain. A missing or ambiguous join blocks state-dependent analysis. Unknown fields remain missing, never guessed. The frontend already stores both IDs and an external-to-internal mapping (`v1/engine/output_processor.py:129,526`); scheduler-side evidence must reconcile with it rather than invent a competing mapping. The frozen n=1 scope does not justify assuming all vLLM mappings are one-to-one.
5. Initial W ends at the first native schedule event. Preemption/readmission does not reset it; subsequent waiting stays inside residence S.
6. Completed, failed and cancelled lifecycles remain distinguishable. In particular, cancellation before admission has no observed service duration, and missing terminal evidence cannot be silently imputed. Frontend abort can synthesize an abort output before scheduler cleanup (`v1/engine/output_processor.py:450`; `v1/engine/async_llm.py:709`). Preserve pre-finish status/first-admission state; abort-output presence is not a successful last-token observation.
7. Buffered events must not change scheduler policy/order, model output or native clock sites. OFF must avoid event capture work; overflow/flush failure invalidates the capture. A/B/C overhead qualification remains a later live gate.

These constraints do not yet constitute a finished patch. Pending: implement collector and join validator; independently review pristine-source patch; test simultaneous admissions, preemption, cancellation and malformed traces; qualify on the pinned GPU runtime.

## Client slice

An explicit opt-in vLLM client mode may send `ignore_eos=true` and `min_tokens=max_tokens=M` for fixed-length requests, or explicit `ignore_eos=false` without a minimum for natural EOS. Generic/MLX defaults must remain unchanged. These are requested settings, not proof that actual N equals M; retain actual usage and finish reason for downstream validation.
