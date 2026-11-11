# Amendment: labeller runtime moves to a rented CUDA GPU (vLLM) — 2026-11-11

**Status: DRAFT, awaiting the researcher's signature on §1. Approval to rent a GPU pod for
labelling only was given in chat on 2026-11-11 ("tôi thuê mà gán nhãn chứ chạy trên mac lâu
quá"). Nothing rented, nothing run on a GPU yet.**

Amends `2026-11-10-paper1-workload-labeller.md` §1 (runtime row) and the `runtime` block of
`analysis/workload/labelling/labeller-config-v1.json`. Everything else in that record stays:
model, revision `0e9e39f2…`, bf16 weights, instruction-v1 (SHA `235420da…`), greedy, `max_tokens`
4, input contract (prefix/suffix ids, `split_special_tokens=True`, truncation 6144 + 2048 above
8192), parse rule and FALLBACK counting.

## 1. Decision

1. The full labelling run (plan Task 8) executes on a rented NVIDIA GPU pod with vLLM's offline
   engine (`analysis/workload/labelling/vllm_backend.py`, `run_labelling --engine vllm`), not on
   the Mac. Reason: measured Mac throughput is 0.37–0.51 prompts/s (50 h for P1A, ≈ 120 h for the
   kept pool); the same job is prefill-only and takes well under an hour on one datacenter GPU.
2. Every label in the frozen labels files comes from the GPU run. The 1,670+ labels produced on
   the Mac before this amendment are not merged; they are kept as a cross-check and their
   agreement rate with the GPU labels on the same units is recorded in the labels manifest.
3. All five partitions are labelled on the pod (D3 of `2026-11-11-paper1-4096-mark-and-mix1-base.md`
   unchanged: MIX1 shares on the kept pool, vault counts only). **Vault rule 4 states that no
   prompt text from a vault is "read, labelled for analysis, or sent to a GPU" before unsealing;
   rule 5 excepts the prompt-only family labeller. This amendment applies rule 5 to a rented GPU:
   vault prompt text is uploaded to the pod solely as labeller input, the pod's copy of the pool
   is deleted before the pod is terminated (runbook §5), and no vault text, raw model answer or
   per-prompt vault statistic is written to any output.** The researcher's signature below covers
   this sentence explicitly.
4. The labels manifest records: vLLM, torch and CUDA versions, GPU model, snapshot identity
   (config/tokenizer SHA-256s and weight blob SHA-256s), batch size, prefix/suffix id SHA-256s,
   and the pod image digest. The chat template and tokenization are the HF tokenizer's, identical
   to the Mac path (same `tokenizer.json`, same `tokenizer_config.json`).
5. Threats to validity gains one sentence: greedy bf16 decoding on CUDA can differ from MLX on a
   few borderline prompts, and batched bf16 inference is not batch-invariant, so a borderline
   label can depend on the other prompts in its batch; the batch size is therefore part of the
   run identity (a resume with another batch size is refused) and the labels file, not the
   hardware, is the frozen artefact.
6. The vLLM version is checked at load (`PAPER1_EXPECT_VLLM_VERSION=0.25.0`, the campaign image's
   vLLM) and recorded with the image digest, GPU model and Mac-vs-GPU agreement (slice-side units
   only) in the labels manifest (`extra`).

## 2. Procedure (`docs/plans/2026-11-11-labelling-pod-runbook.md`)

Smoke of 20 P1A prompts first (compare with the Mac smoke labels), then P1A, OPEN, the three
vaults; `finalize` locally; pod released. Estimated pod time 1–2 h.

## 3. Sign-off

- Researcher: ____ Date: ____ Decision: ____
