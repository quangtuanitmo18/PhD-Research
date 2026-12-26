# Paper 1 decision note: WP5 G2 (b) is measured over admitting scheduler steps only (2026-12-05)

- **Status:** DECIDED by the researcher in chat, 2026-12-05 ("Accept, note it"). **Category B**: it fixes how a signed gate (WP5 G2 (b), record `2026-11-11-paper1-wp5-q1-state-contract.md` §3) is measured with the telemetry that exists. It changes no threshold.
- **Found by:** the review of plan C tasks 8–11 on branch `feature/paper1-main-campaign-code` (fix rounds 1–2, commits `86c18eb`, `c04f5bb`). Read from code; nothing run on real data.

## 1. The limitation

- WP5 G2 (b) asks for the fraction of **scheduler decisions** that are blocked: waiting > 0 and running < K after the step. The pass rule (blocked/decisions ≤ 0.05 → K configured) is unchanged.
- The admission collector writes an event only for a scheduling step that admits at least one request (FIRST_SCHEDULED / READMITTED, with a `decision_id`). A step that admits nobody writes no event (`src/paper1/vllm_admission.py` ~2365–2392; the vLLM patch calls the collector after the step).
- The typical KV-blocked step admits nobody. So it cannot be counted, and the measured fraction is over **admitting steps only**. This biases G2 (b) toward `CONFIGURED`.

## 2. Decision

1. G2 (b) is computed as implemented: blocked / decisions over admitting steps, each decision judged from its own post-step snapshot (`running_ids`, `waiting_ids`), grouped by non-null `decision_id`.
2. No proxy (all events, time-weighted) is adopted.
3. The limitation is **stated** wherever G2 is reported: in the WP5 re-sign with values, and in the manuscript's limitations. Suggested wording: "G2 (b) counts only scheduler steps that admitted at least one request; steps that admitted none leave no trace in the collector, so KV blocking may be understated."
4. The G2 output carries a basis label saying so (code task, plan C final wave).

## 3. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-05 | "Accept, note it" (in chat, choosing between accepting the admitting-steps-only measure and drafting a proxy note) |

## 4. Appended: reviewer addition (2026-12-05)

- **Reviewer comment** (relayed by the researcher in chat, 2026-12-05): the decision stands; the gate is computed as coded and no proxy replaces it. One addition, descriptive only.
- **Done in code** (`feature/paper1-main-campaign-code`, commit `6dbb2a5`): beside G2 (b), the G2 output reports per run and per cell the share of time with waiting > 0 and running < K, from all trace events, with episode count, median, p99 and longest duration. It is labelled `gate: false` and changes no verdict. G2 (b) carries `decision_basis: "ADMITTING_STEPS_ONLY"`. §2 item 2 above is read as "no proxy replaces the gate".
- **Snapshot semantics, checked in the collector and the vLLM patch:** each event's `running_ids` / `waiting_ids` is the scheduler state after that event's change; the time is `monotonic_ns` (PREEMPTED takes it from vLLM's float clock). Input: the per-run trace segment, which is byte-identical to the session trace at its offset, with the server idle on both sides.
- **Pilot 2, reproduced** (11 open-loop runs; independent script and the committed code agree exactly): time share 0.0152–0.0863 %; episode median 0.238–0.423 ms; longest 0.584–10.726 ms in the ten Poisson runs; one 495.078 ms episode in PILOT-E6-BURST075 seed 11, where G2 (b) has 1 blocked decision of 1 023; 0 preemptions.
- **The 495 ms episode** (inferred from the trace, not logged per step): a burst of four requests arrived within 0.17 ms; the step admitted two prefills that used the whole per-step token budget (`max_num_batched_tokens` 8 192, chunked prefill, synchronous scheduling), so the other two waited for that ~8 192-token step to finish (~495 ms). KV usage was 0.6–1.7 %. The limit was the token budget, not the 16 slots and not KV.
- **KV:** the servers that ran these runs logged a KV cache of 1 046 448 tokens (the figure 1 044 848 is from an earlier server start that ran none of them); `max_model_len` 8 192; 16 × 8 192 = 131 072 tokens, 12.5 % of the cache. 0 preemptions.
- **Limitation sentence, extended:** "G2 (b) counts only scheduler steps that admitted at least one request. A descriptive measure over all events shows the state 'requests waiting while fewer than 16 run' for 0.015–0.086 % of the time in pilot 2, mostly sub-millisecond gaps between arrival and admission; the longest (495 ms, one burst run) was a full prefill step under the 8 192-token step budget. The KV cache (1 046 448 tokens) is about 8 times 16 × 8 192, and no preemption occurred."
