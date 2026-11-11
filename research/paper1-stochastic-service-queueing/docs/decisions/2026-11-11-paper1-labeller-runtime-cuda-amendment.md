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
   unchanged: MIX1 shares on the kept pool, vault counts only). Vault prompt text is sent to the
   pod only for labelling (design vault rule 5, labelling exception); no vault text or raw model
   answer is written to any output, as on the Mac.
4. The labels manifest records: vLLM, torch and CUDA versions, GPU model, snapshot identity
   (config/tokenizer SHA-256s and weight blob SHA-256s), batch size, prefix/suffix id SHA-256s,
   and the pod image digest. The chat template and tokenization are the HF tokenizer's, identical
   to the Mac path (same `tokenizer.json`, same `tokenizer_config.json`).
5. Threats to validity gains one sentence: greedy bf16 decoding on CUDA can differ from MLX on a
   few borderline prompts; the labels file, not the hardware, is the frozen artefact.

## 2. Procedure (`docs/plans/2026-11-11-labelling-pod-runbook.md`)

Smoke of 20 P1A prompts first (compare with the Mac smoke labels), then P1A, OPEN, the three
vaults; `finalize` locally; pod released. Estimated pod time 1–2 h.

## 3. Sign-off

- Researcher: ____ Date: ____ Decision: ____
