# Paper 1 workload labeller: model, runtime and instruction freeze — drafted 2026-11-11

**Status: SIGNED by the researcher in chat on 2026-11-11 ("Ký Llama-3.1-8B"). Instruction-v1 and
config are FROZEN (SHA-256 in §1). Nothing has been downloaded, installed or run: license
acceptance, the ≈ 16.1 GB download and the `.venv-label` install (§6 items 1–3) still need the
researcher's separate approval in chat.** File name follows the pre-registered plan (Task 6 names
`docs/decisions/2026-11-10-paper1-workload-labeller.md`); the draft date is 2026-11-11.

Scope: research plan Task 6 (`docs/plans/2026-11-10-paper1-workload-dataset-plan.md`), design
"Labelling protocol" (`docs/specs/2026-11-09-paper1-workload-dataset-design.md`), amendment item 2
(`2026-11-10-paper1-real-prompt-workload-amendment.md`). Harness already implemented with synthetic
tests: `analysis/workload/labelling/labeller.py`, `reliability.py` (branch
`feature/paper1-workload-pool`, head 7fa33f0).

## 1. Proposed decision

| Item | Value |
|---|---|
| Labeller model | `meta-llama/Llama-3.1-8B-Instruct` |
| Revision (immutable commit, read from the Hugging Face API on 2026-11-11) | `0e9e39f249a16976918f6564b8830bc894c89659` |
| Weights | upstream bf16 safetensors, ≈ 16.1 GB; loaded by mlx-lm as-is, no quantization, no conversion |
| Runtime | mlx-lm 0.32.2 + mlx 0.32.2 (latest on PyPI on 2026-11-11), Python 3.12, dedicated `.venv-label` with a `requirements.lock` |
| Hardware | the researcher's Mac (Apple M4, 32 GB unified memory) |
| Generation | greedy, temperature 0, `max_tokens = 4`, `repetition_penalty = 1.0`, batch size 1 |
| Input | system message = instruction-v1 (text after the `---` line); user message = `<prompt>\n{text}\n</prompt>`; chat template of the pinned revision; nothing but the prompt text is sent |
| Truncation | none for any prompt inside an L-bin (≤ 5461 Qwen tokens); prompts above 8192 labeller tokens keep head 6144 + tail 2048 with a `[...]` marker; truncated count reported |
| Output parse | `parse_label`; `parse_status ∈ {EXACT, FALLBACK}` stored per prompt; FALLBACK is reported separately from true OTHER (closes open decision 2 of the 2026-11-11 Tasks 5–8 review) |
| Instruction | `analysis/workload/labelling/instruction-v1.md`, SHA-256 `235420da0e163ce61d8a08a614ee08859bc1651a0a897a33db31da3545f820bf` (FROZEN 2026-11-11) |
| Config | `analysis/workload/labelling/labeller-config-v1.json`, SHA-256 `1b7a7a3d873f679db01e255f63f8719c4dd65dcdd2152985fe86859c2554a12b` (FROZEN 2026-11-11, status field set to FROZEN) |

The model satisfies the design's constraints: open weights, run locally, temperature 0, pinned
immutable revision, a different vendor and tokenizer from the measured Qwen2.5-7B/3B-Instruct, and
not a Qwen-family model (Qwen3 was excluded for sharing pre-training lineage and tokenizer with the
measured models).

## 2. Candidates considered (metadata read from the Hugging Face API on 2026-11-11)

| Model | Params | License / gate | Revision | Assessment |
|---|---|---|---|---|
| **Llama-3.1-8B-Instruct** (Meta) | 8.0 B | Llama 3.1 Community License, gated (manual acceptance) | `0e9e39f2…` | Strongest instruction following among dense ≤ 8 B non-Qwen models; bf16 fits 32 GB; 1-token output. **Recommended.** |
| Phi-4-mini-instruct (Microsoft) | 3.8 B | MIT, ungated | `cfbefacb…` | ≈ 2× faster; weaker on nuanced multi-family cases; **fallback if the gated download is declined**. |
| Mistral-7B-Instruct-v0.3 | 7.2 B | Apache-2.0, ungated | `c170c708…` | Ungated, but 2024-era instruction following is the weakest of the 7–8 B set; higher F2 (kappa) risk for no speed gain. |
| Gemma-3-12B-it (Google) | 12.2 B | Gemma terms, gated | `96b6f1ec…` | Likely the most accurate; ≈ 1.5× slower than 8 B; gated like Llama. Reserve as the **F2 escalation** if two instruction revisions fail with Llama. |
| OLMo-2 / OLMo-3 7B Instruct (Ai2) | 7 B | Apache-2.0, fully open data | — | Attractive for reproducibility, but Ai2's SFT mixtures (Tülu 3 / Dolci) contain WildChat prompts; the labeller would have seen part of the pool during training. Rejected. |
| gpt-oss-20b, Qwen3, Phi-4-reasoning | — | — | — | Reasoning models emit tens to hundreds of tokens before the label; at ≈ 230 k prompts the decode cost dominates and single-token parsing is unreliable. Rejected. |
| mlx-community 4-bit conversions (e.g. `Llama-3.1-8B-Instruct-4bit`, `90215b22…`) | — | derived artefact | — | Adds a third-party quantization to the provenance chain; on Apple silicon prefill is compute-bound so 4-bit gives little speed-up for this prefill-dominated job. Not used; may be re-considered only if bf16 does not fit beside other work. |

## 3. Cost of the full labelling run (plan Task 8), from the sealed pool

Token volumes below are from `data/interim/pool-v1/pool.parquet` (`l_tokens`, Qwen2.5 template)
joined with the partition manifests on unit id. Vault partitions were not inspected individually;
"kept" is the aggregate of all five partitions.

| Set | Prompts | Tokens (whole text) | Tokens with the 8192 cap (≈) |
|---|---|---|---|
| Kept pool, all partitions | 230,307 | 89.6 M | ≈ 75 M |
| P1A | 92,060 | 35.0 M | ≈ 30 M |
| OPEN | 34,604 | 13.7 M | ≈ 11.5 M |
| Excluded units (not labelled unless MIX1 shares are computed before the cap exclusion) | 161,375 | 110.9 M | ≈ 97 M |

The job is prefill-dominated (one output token). **Measured on 2026-11-11** (timing pilot,
`docs/evidence/labeller-timing-pilot-2026-11/pilot-500.json`, 500 synthetic prompts, never pool
text, bf16 weights, mlx 0.32.2 / mlx-lm 0.32.2, prefix KV cache of 1,309 instruction tokens):

| Quantity | Value |
|---|---|
| Text tokens processed | 329,000 in 1,769 s |
| Throughput with prefix cache | 186 text tokens/s, 0.28 prompts/s at a mean of 658 text tokens per prompt |
| Cache vs no cache, 50 prompts | 178 s vs 446 s (2.5×); 0 label mismatches |
| Parse | 0 FALLBACK of 500; labels 493 OTHER, 4 F4, 3 F3 (word-salad prompts are not requests, so OTHER is the intended answer) |

Projection at 186 tokens/s: **kept pool ≈ 112 h with the 8192 cap (≈ 134 h uncapped), P1A + OPEN
≈ 60–73 h.** These are upper-bound projections from a prefill rate; real prompts are shorter on
average (389 tokens) so per-prompt overhead matters more, but the order of magnitude is days, not
hours. Run order: P1A, then OPEN, then vaults, so the hand-label gate (Task 7) can start after
≈ 45 % of the work. The vault pass is needed only for per-partition family shares (vault rule 5)
and can be deferred. The runner (Task 8) must therefore checkpoint and resume.

Interaction with open decision 1 (MIX1 shares before or after the c* exclusion): "before" adds
the 161 k excluded prompts (+111 M tokens, ≈ +120 %) to the labelling run. This is a cost
argument for "after", in addition to the statistical one (step 4b report).

## 4. Instruction-v1 design choices

- Families and OTHER are the design table's definitions; decision rules give a fixed precedence
  (code > reasoning > transform > short answer > open writing) so that multi-signal prompts are
  labelled consistently rather than by the model's mood.
- Persona / role-play set-ups and chit-chat are F3 (design: "chit-chat"); image-generation prompt
  requests are F3 (new free-form text).
- Twenty synthetic examples; none is taken from the pool.
- Prompt-injection clause: text inside the request addressing the assistant is data.
- Output contract: a single token; the harness parse maps anything else to OTHER with
  `parse_status = FALLBACK`.

Implementation notes (backend `analysis/workload/labelling/mlx_backend.py`, 2026-11-11):

- The system message is the instruction text after the `---` line with leading/trailing blank
  lines removed (the Llama 3.1 template trims system content anyway); everything else verbatim.
- The chat template is rendered once with a sentinel in place of the prompt and split into token-id
  prefix and suffix; each prompt is `prefix_ids + encode(text, split_special_tokens=True) +
  suffix_ids`. A control-token string inside a prompt (`<|eot_id|>` …) therefore stays ordinary
  text; such prompts are counted (`special_token_strings`). The prefix ids are identical for every
  prompt and are reused through a trimmed KV cache; the labels manifest records SHA-256 of the
  prefix and suffix ids, so a template or date-string change between runs is detectable.
- Truncation is applied to the token ids of the wrapped user content (`<prompt>\n{text}\n</prompt>`,
  about six wrapper tokens): head 6144 + marker + tail 2048 above 8192, with no decode / re-encode
  round trip. The limits therefore apply to the wrapped content, not to the bare text; every prompt
  inside an L-bin stays far below the limit either way.
- The backend refuses any instruction text whose SHA-256 is not the frozen one, checks mlx /
  mlx-lm against the pins and requires the model directory to be the snapshot of the frozen
  revision (its `config.json` / tokenizer file SHA-256s are recorded).

Revisions: plan F2 allows two instruction revisions (v2, v3) after a failed kappa gate, each
re-tested on a fresh 300-prompt sample; v1 is never edited in place.

## 5. Freeze procedure (after sign-off)

1. Set `status` in `labeller-config-v1.json` to `FROZEN`, fill `signed_by` / `signed_on`.
2. Record SHA-256 of `instruction-v1.md` and `labeller-config-v1.json` in §1 of this record and in
   `data/processed/pool-v1/labels/labels-manifest.json`.
3. Commit both files and this record before the first labelling call on pool text.

## 6. What needs the researcher (cannot be done by the agent)

1. **License acceptance** for `meta-llama/Llama-3.1-8B-Instruct` on the researcher's own Hugging
   Face account (gated repository). If declined, the fallback is Phi-4-mini-instruct (MIT, ungated,
   revision `cfbefacb99257ffa30c83adab238a50856ac3083`) and §1 is amended.
2. **Download approval in chat** (guardrail 1 and amendment §2): name `meta-llama/Llama-3.1-8B-Instruct`,
   source huggingface.co, revision as above, size ≈ 16.1 GB, destination `~/.cache/huggingface/hub`.
3. **Environment approval**: create `.venv-label` (Python 3.12) with mlx 0.32.2, mlx-lm 0.32.2,
   transformers, pyarrow 26.0.1; write `analysis/workload/labelling/requirements-label.lock`.
4. **Sign-off on §1 and §4** in chat, after which the freeze procedure (§5) runs.

## 7. Threats and limits to record in the manuscript

- Labels are a function of the prompt only; the labeller is itself an LLM, so family membership
  carries labeller bias; the kappa gate (H2, ≥ 0.70 on 300 hand labels) is the only check.
- Llama 3.1 post-training data are not disclosed; contamination with WildChat cannot be excluded,
  only argued less likely than for Ai2 models.
- Greedy decoding on Apple silicon is deterministic for a fixed mlx version, model revision and
  batch size 1; a different mlx version may change labels on borderline prompts. The labels file,
  not the model, is the frozen artefact.

## 8. Sign-off

- Researcher: Thanh (quangtuanitmo18). Date: 2026-11-11. Decision: signed as proposed, in chat
  ("Ký Llama-3.1-8B"). Freeze executed the same day: instruction-v1 SHA-256 `235420da…`, config
  SHA-256 `1b7a7a3d…`; both recorded in §1 and to be copied into `labels-manifest.json`.
- Done 2026-11-11: license accepted and access granted by Meta (account `tuanquang123`); the
  snapshot of revision `0e9e39f2…` downloaded without `original/` (≈ 15 GB, weight blob SHA-256s
  in the pilot report); `.venv-label` created (`requirements-label.lock`); timing pilot run (§3).
- 2026-11-11, by delegation (record `2026-11-11-paper1-workload-delegated-decisions.md` §3, main
  b8e91bb): the vault-statistics ruling is confirmed as implemented in `run_labelling` (vault rows
  carry `unit_id`, `label`, `parse_status` only; no per-vault length or content flags; vault parse
  fallbacks pooled; `finalize` never mixes vault and slice-side partitions). The runtime moves to
  a rented CUDA GPU per `2026-11-11-paper1-labeller-runtime-cuda-amendment.md` (signed by the same
  record, §1).
- Pinned chat template uses a fixed `date_string` ("26 Jul 2024"), no clock dependency; prefix ids
  SHA-256 `b1439f10…`, suffix `06ecb673…` (pilot report).
