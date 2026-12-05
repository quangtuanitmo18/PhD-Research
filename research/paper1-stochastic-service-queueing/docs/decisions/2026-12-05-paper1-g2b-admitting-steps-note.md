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
