# Gate G-LIC — license verification for the real-prompt workload pool

- Plan: `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`, Task 1 [GATE].
- Decision record: `docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md`.
- Access date for every URL below: **2026-11-10**. Method: dataset cards, repository LICENSE files and
  Hugging Face / GitHub metadata APIs were read; **no dataset content was downloaded**. Snapshots of
  the license texts and cards that drive a decision are stored under `snapshots/` with SHA-256 in
  `SHA256SUMS.snapshots`.
- Not legal advice. "Verified" means: the license is stated by the dataset's own publisher on its
  card or repository and the text was read; it does not certify third-party rights in the contents.

## Verdict

| Source | Role in the plan | License (verified) | Redistribute prompt texts? | G-LIC |
|---|---|---|---|---|
| WildChat-1M (allenai) | primary prompt source | ODC-BY 1.0 | yes, with ODC-BY notice | **PASS** |
| LongBench v1 as packaged (`zai-org/LongBench` `data.zip`) | long-context L≈4096 | no data license stated on the dataset card; GitHub MIT covers the repository code | not established | **FAIL (as a package)** |
| Qasper (original, `allenai/qasper`) | long-context F1 candidate | CC BY 4.0 | yes, with attribution | **PASS (license)** — see feasibility note |
| GovReport (original, `launch/gov_report`) | long-context F2 candidate | CC BY 4.0 | yes, with attribution | **PASS (license)** — see feasibility note |
| HotpotQA (original) | long-context F1 candidate | CC BY-SA 4.0 | yes, share-alike | PASS (license) — not length-feasible, see note |
| 2WikiMultihopQA (original) | long-context F1 candidate | Apache-2.0 | yes | PASS (license) — not length-feasible, see note |
| MuSiQue (original) | long-context F1 candidate | CC BY 4.0 | yes | PASS (license) — not length-feasible, see note |
| QMSum (original) | long-context F2 candidate | repo MIT; underlying parliamentary transcripts' terms not verified | not established for all contents | **FAIL (not fully verified)** |
| Multi-News | long-context F2 candidate | LILY Lab "Dataset Usage Agreement": non-commercial research only, "without extending any license" | **no** | **FAIL** |
| NarrativeQA | long-context F1 candidate | Apache-2.0 card; contents include third-party movie scripts | not established for contents | **FAIL** |
| TriviaQA | LongBench few-shot | card says `unknown` | not established | **FAIL** |
| MultiFieldQA-en | LongBench single-doc QA | none stated; documents include "PDF documents indexed by Google" | no | **FAIL** |
| SAMSum, TREC, LCC, RepoBench-P, passage_* | LongBench few-shot / synthetic / code | not verified (SAMSum card not reachable at `Samsung/samsum`) | — | **FAIL / out of scope** |
| BurstGPT (HPMLL) | realism comparison only (no prompts) | CC BY 4.0 | yes (trace only; we redistribute nothing) | **PASS** |
| GSM8K (`openai/gsm8k`) | fill-in F5, conditional on H1 shortfall | MIT | yes | PASS (conditional use) |
| MBPP (`google-research-datasets/mbpp`) | fill-in F4, conditional on H1 shortfall | CC BY 4.0 | yes | PASS (conditional use) |

**Gate result: G-LIC PASSED for WildChat-1M and BurstGPT. For the long-context source, LongBench v1
as a package does not pass; its subsets traced to their original datasets pass the license check
only for Qasper, GovReport, HotpotQA, 2WikiMultihopQA and MuSiQue.** Whether any of these can
actually fill the L≈4096 bin without padding or truncation is a separate feasibility question
(section 3) that needs a researcher decision before Task 5 seals the partition.

## 1. WildChat-1M — PASS

- URL: https://huggingface.co/datasets/allenai/WildChat-1M
- Pinned revision (HF commit): `7d6490e462285cf85d91eabea0f9a954fbddcd1f`, lastModified 2024-10-17.
  Not gated. 14 Parquet shards `data/train-000{00..13}-of-00014.parquet`.
- Size (HF dataset-viewer API): 837,989 rows; 3,360,836,020 bytes of Parquet (≈ 3.36 GB).
- License: ODC-BY 1.0 (card metadata `license: odc-by`; `LICENSE.md` in the repo is the full
  ODC-BY text). Card: "2024-06-26: License Change … ODC-BY … retroactively applied to any previous
  downloads under the ImpACT license."
- Content state at this revision (card "Updates"): toxic conversations removed (2024-07-22);
  conversations flagged for PII / sensitive information removed (2024-10-17); de-identified with
  Microsoft Presidio and hand-written rules. The toxic-inclusive WildChat-1M-Full is gated and is
  **not** needed.
- Snapshots: `snapshots/wildchat-1m-README@7d6490e.md`, `snapshots/wildchat-1m-LICENSE@7d6490e.md`.

### Attribution obligations (ODC-BY §4)

- §4.2 (publicly conveying the database or a derivative database — this applies to the reproducibility
  package that ships prompt texts): convey under ODC-BY only; include a copy or the URI of the license
  in the derivative and in its documentation; keep existing notices intact.
- §4.3 (publicly using a produced work — this applies to the article): a notice such as the license's
  own example: "Contains information from WildChat-1M
  (https://huggingface.co/datasets/allenai/WildChat-1M) which is made available under the ODC
  Attribution License (https://opendatacommons.org/licenses/by/1-0/)."
- ODC-BY governs the database, "not the contents of the Database individually". User prompts may quote
  third-party text; this is a stated limitation of redistributing prompt texts, not a blocker.
- Citation requested by the card: Zhao, Ren, Hessel, Cardie, Choi, Deng. "WildChat: 1M ChatGPT
  Interaction Logs in the Wild." ICLR 2024 (https://openreview.net/forum?id=Bl8u7ZRlbM;
  arXiv:2405.01470). Optional: Deng et al., "WildVis", arXiv:2409.03753.

### Findings that affect the implementation (not license issues)

1. **There is no "user id" field.** The card exposes `hashed_ip` ("the most common hashed IP address in
   the conversation", top level and per user turn) and `header` (accept-language, user-agent), and says
   the two together "might be useful for linking multiple conversations from the same user". The
   design's "hashed WildChat user id" therefore has to be operationalized. Recommended: partition
   unit key = `hashed_ip` alone (coarser than `hashed_ip`+`header`, so it can only merge users,
   never split one user across partitions; leakage-conservative). This needs the researcher's
   confirmation (implementation plan, open question Q1).
2. `conversation_hash` is **not unique** ("different conversations with the same content will share the
   same hash"). Prompt unit id = `turn_identifier` of the first user turn.
3. The dataset contains conversations with **empty user inputs**; Task 3 must drop empty first turns.
4. `language` at the top level is the conversation's majority language; the first user turn also has
   its own `language`. The English filter should use the first user turn's own `language`.

## 2. Long-context candidates

### 2.1 LongBench v1 as packaged — FAIL

- URL: https://huggingface.co/datasets/zai-org/LongBench (formerly `THUDM/LongBench`), revision
  `5e628be450b7e67fb7ae6e201bd6d8f7056f7672`, file `data.zip` 113,932,529 bytes.
- The dataset card has no `license` field and no licensing section (snapshot
  `snapshots/longbench-hf-README@5e628be.md`). The GitHub repository https://github.com/THUDM/LongBench
  is MIT ("Copyright (c) 2023 THU-KEG & Zhipu AI"), which covers the repository; the data archive is
  hosted separately on Hugging Face and the card states no data license. The card itself says the
  subsets are built from or "directly use the data provided by the original papers", so their rights
  follow the original datasets. Conclusion: do not use the package; if long-context items are used,
  take them from the original datasets below.
- LongBench subsets also have only 150–200 items each, which cannot fill ≥ 64 prompts × 3 splits per
  cell from the 40 % P1A share in any case (inference from the card's item counts).

### 2.2 Original datasets

| Dataset | URL | Pinned revision | License evidence | Notes |
|---|---|---|---|---|
| Qasper | https://huggingface.co/datasets/allenai/qasper | `fdc9d8214fbab5dd782958601db4d678e6934a54` | card metadata `cc-by-4.0`; Licensing section "CC BY 4.0" | 5,049 questions over 1,585 NLP papers (source: S2ORC); 14,700,917 bytes |
| GovReport | https://huggingface.co/datasets/launch/gov_report | `32feeaede49fed993aef070bc4da09263fd0429a` | card metadata `cc-by-4.0`; Licensing section "CC BY 4.0"; producers: CRS and GAO editors | 58,398 rows over all configs; 3,575,716,194 bytes |
| HotpotQA | https://huggingface.co/datasets/hotpotqa/hotpot_qa | `1908d6afbbead072334abe2965f91bd2709910ab` | card metadata `cc-by-sa-4.0` | share-alike obligation on derived prompt texts |
| 2WikiMultihopQA | https://github.com/Alab-NII/2wikimultihop | GitHub API (pushed 2023-08-21) | repository license Apache-2.0 | |
| MuSiQue | https://github.com/StonyBrookNLP/musique | GitHub API (pushed 2024-06-12) | repository license CC-BY-4.0 | |
| QMSum | https://github.com/Yale-LILY/QMSum | GitHub API (pushed 2023-08-29) | repository MIT | contents include Canadian/Welsh parliamentary transcripts whose reuse terms were not checked → FAIL |
| Multi-News | https://github.com/Alex-Fabbri/Multi-News | — | GitHub `NOASSERTION`; `LICENSE.txt`: "non-commercial research and educational purposes only … without extending any license" (snapshot `snapshots/multi-news-LICENSE.txt`) | FAIL |
| NarrativeQA | https://huggingface.co/datasets/deepmind/narrativeqa | `2e643e7363944af1c33a652d1c87320d0871c4e4` | card `apache-2.0` | contents include copyrighted movie scripts → FAIL for redistribution |
| TriviaQA | https://huggingface.co/datasets/mandarjoshi/trivia_qa | `0f7faf33a3908546c6fd5b73a660e0f8ff173c2f` | card `unknown` | FAIL |

## 3. Feasibility note for L≈4096 (inference, not verified by running)

The bin is 3,072–5,461 tokens under the pinned Qwen2.5 chat template, NATURAL_EOS prompts are never
padded or truncated (design, "L bins"), and P1A needs ≥ 64 prompts × 3 splits (+ WARMUP) per
non-EMPTY (family × bin) cell from a 40 % share, i.e. on the order of ≥ 500 in-bin units per family
in the pool.

- HotpotQA / 2WikiMultihopQA / MuSiQue: the original contexts are short paragraph sets; LongBench
  reached 4–11k words only by **adding distractor articles** — a construction step that amounts to
  padding. Not usable for a NATURAL_EOS bin without a new construction rule.
- Qasper: 1,585 full papers; full NLP papers commonly exceed 5,461 tokens, so only a fraction would
  fall in the bin without truncation, and items cluster by paper (unit = paper id).
- GovReport: documents are long (LongBench reports ≈ 8,700 words on average), so most exceed the
  bin; a minority may fit.
- Both Qasper and GovReport need a **prompt template** (instruction + document); choosing one is a
  design decision not yet made in the design doc.
- WildChat-1M itself contains long pasted-document first turns (summarise / answer-about-this),
  which is exactly the design's fallback for F1/F2 at 4096.

**Recorded fallback (plan Task 1, last item):** if no long-context source is adopted, the L≈4096
bin is filled from long English WildChat first turns, families F1/F2 only; F3–F5 at 4096 are
declared EMPTY if they fall below the minimum. This fallback is consistent with G-LIC as recorded
here; adopting Qasper/GovReport instead requires (a) a template choice and (b) a decision before
Task 5 seals the partitions, because pool units cannot be added after sealing.

## 4. BurstGPT — PASS

- URL: https://github.com/HPMLL/BurstGPT (mirror https://huggingface.co/datasets/lzzmm/BurstGPT,
  revision `46208e6e8f710e67660d98d986e31276f623678b`, no license on the HF card).
- Pinned commit: `d895a53bb7b8ec137d0d2fe203b335835a78c10a`; release `v2.0`.
- License: CC BY 4.0 (GitHub license API `CC-BY-4.0`; `LICENSE` text "Attribution 4.0 International",
  snapshot `snapshots/burstgpt-LICENSE@d895a53.txt`).
- Contents: request/response token counts and timestamps of Azure OpenAI GPT-3.5/GPT-4 traffic; no
  prompt text. Columns include `Model`, `Request tokens`, `Response tokens`, `Total tokens`.
- Caveat for Task 15: `Response tokens` are counted by the OpenAI-side tokenizer, not Qwen2.5's;
  the KS comparison is of distribution shape across tokenizers and must say so.

## 5. Fill-in benchmarks (conditional on an H1 shortfall only)

| Dataset | URL | Pinned revision | License |
|---|---|---|---|
| GSM8K | https://huggingface.co/datasets/openai/gsm8k | `740312add88f781978c0658806c59bc2815b9866` | MIT (card metadata) |
| MBPP | https://huggingface.co/datasets/google-research-datasets/mbpp | `4bb6404fdc6cacfda99d4ac4205087b89d32030c` | CC BY 4.0 (card metadata) |

Neither is requested for download now; they are only used if Task 9 shows a thin F4/F5 cell, and
they would have to be in the pool before Task 5 seals the partitions (same ordering issue as §3).

## 6. Open items for the researcher

1. Confirm the partition key `hashed_ip` for "hashed user id" (§1, finding 1).
2. Long-context route for L≈4096: (A) WildChat-only fallback, or (B) add Qasper and/or GovReport
   originals with a template to be specified — decided before Task 5.
3. Fill-in benchmarks: decide before Task 5 whether GSM8K/MBPP enter the pool pre-emptively
   (partitioned like any source, used only on shortfall) or are dropped from the plan.
