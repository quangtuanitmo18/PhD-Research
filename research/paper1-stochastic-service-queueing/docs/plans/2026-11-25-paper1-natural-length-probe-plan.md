# Paper 1 — step 2 of the post-pilot plan: natural answer length of Qwen (probe plan)

- **Date:** 2026-11-25. **Status:** plan. The rental needs the researcher's approval in chat. The probe is design input, not evidence for any hypothesis; every number it produces is labelled PROBE.
- **Under:** final plan after pilot 1 (2026-11-25), step 2; amendment log entry 4.

## 1. Question

How long are the natural answers of Qwen2.5-7B-Instruct and Qwen2.5-3B-Instruct, per MIX1 input mark, when the output cap is far above the current M? The answer fixes the uniform cap M* (step 3) by the rule in §5, which is set now, before any data.

## 2. Sample (fixed before the run)

- Pool: the signed slice `environment/nvidia/release-assets-v2/slice/slice-manifest.json`, cells `<L>|TRAIN` only. Sizes: L 64 → 7 309 units, 256 → 2 158, 1024 → 1 086, 4096 → 258. **No SELECTION, FINAL or WARMUP unit is read.**
- Draw: 120 units per mark (480 in total), uniformly without replacement, with `random.Random("paper1-step2-natural-length-2026-11-25")`. The sorted unit ids per mark are written to a sample file before the rental, and its SHA-256 is recorded in this plan's evidence.
- Repeat subset: 100 of the 480 (25 per mark), drawn with the same generator after the main draw. They are served a second time at concurrency 1 (§3).
- Prompt text exists only in the transfer file uploaded to the pod and in memory. Results store unit id, mark, model, concurrency, output token count N, `finish_reason` and timing. They store no text.

## 3. Procedure (one pod, A100 SXM 80 GB, same class as main)

1. Engine as in the v4 configs: vLLM 0.25.0 (`vllm/vllm-openai:v0.25.0`), BF16, `max_model_len` 8192, `max_num_seqs` 16, `max_num_batched_tokens` 8192, chunked prefill on, prefix cache off, `gpu_memory_utilization` 0.90. The models are pinned to the same revisions (7B `a09a3545…`, 3B `aa8e7253…`).
2. Requests use the v4 generation contract: the signed chat template, temperature 0, top_p 1, top_k −1, no penalties, `ignore_eos` false, no `min_tokens`, `max_tokens` 2048. No request seed: the v4 collect backend sends none although `request_seed_enabled` is true (`2026-11-15-paper1-dr4-e6-request-reuse-note.md`), so decoding is greedy at temperature 0 with no seed, as in v4. The probe uses `stream: false`; the harness streams. L 4096 + 2048 ≤ 8192 holds.
3. For each model, 7B first:
   - (a) all 480 prompts at concurrency 16, in a shuffled order (seeded);
   - (b) the 100-prompt subset at concurrency 1.
   - One warm-up pass of 20 prompts not in the sample (TRAIN, same generator) before (a), discarded.
4. Copy the result files to the Mac, verify their SHA-256, then terminate the pod.

## 4. Report (per mark × model)

- N quantiles (10, 25, 50, 75, 90, 95, 99 %), mean, SCV of N, and the share of answers longer than 512, 1 024 and 2 048 tokens (the last is the share truncated at the probe cap).
- corr(L, N) (Spearman), within and across marks.
- From (b) against (a): the share of subset prompts whose N changes between concurrency 1 and 16, and the distribution of |ΔN|. Pilot 1 already shows N is not reproducible at temperature 0: 7B prompts served in more than one run with at least one natural stop changed N in 64 % of cases (120 of 188), median |ΔN| 35 tokens, maximum 420; 46 flipped between a cap hit and a natural stop.

## 5. Rule for M* (fixed now)

M* = the smallest of {512, 1 024, 2 048} with at most 10 % of 7B answers truncated **in every mark**. For each candidate, also report:
- the expected cap hits and natural stops per mark at the planned TRAIN sizes (DR-3 R3.8 needs at least 50 of each, for 7B and 3B);
- the expected mean service time;
- the main-campaign time and cost under the current design.

If the rule gives 2 048, if no candidate meets it, or if it conflicts with R3.8, the probe stops at the report and the reviewer decides.

## 6. Time and cost

| Item | Estimate |
|---|---|
| Pod start, weight download (about 15 + 6 GB), two engine starts | about 20–30 min |
| 7B (a): 480 prompts at c = 16, at most 2 048 tokens each (about 19 ms per token at c = 16) | about 10–20 min |
| 7B (b): 100 prompts at c = 1 (about 12 ms per token) | about 10–25 min |
| 3B (a) + (b) | about 10–25 min |
| Copy and verify | about 5 min |
| **Total** | **about 1–1.7 h; at 2.19 USD/h about 2.2–3.7 USD** |

Caps, with at least 50 % margin and never a restart over a cap: **2.5 h and 6 USD**. The reviewer expected "well under 1 USD"; that holds only on a cheaper GPU class. A cheaper class would not answer 2.3 (batch composition) for the hardware of the main campaign, so this plan keeps the A100.

**Fallback (no rental):** MLX on the Mac with the same sample. It needs a 4-bit or 8-bit conversion, so N may differ from BF16 vLLM. It is reported as a caveat and gives no answer to 2.3.

## 7. What this plan does not do

It changes no config, asset or signed parameter, and produces no data for DEV or FINAL. M* is fixed only by the step-3 amendment after review and signature.
