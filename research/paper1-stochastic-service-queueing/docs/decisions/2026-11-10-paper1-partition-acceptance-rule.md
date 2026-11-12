# Workload pool: partition acceptance rule and pre-seal checks — 2026-11-10

**Status: SIGNED by the researcher in chat on 2026-11-10 ("Ký R-a"): remedy R-a adopted. Category B (affects how partitions and splits
are realized). Written before any cluster or partition-unit statistic of the real pool was looked at.**

Refers to: plan `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` (Task 5, Task 9),
implementation plan `docs/plans/2026-11-10-paper1-workload-pool-plan.md` (Tasks 3–4, 6),
decision record `docs/decisions/2026-11-10-paper1-workload-pool-open-questions.md` (Q1: user key = `hashed_ip`).

## 1. Problem

Partition units are formed by union-find over the user key (`hashed_ip`) and near-duplicate clusters
(char 5-gram, Jaccard ≥ 0.80). WildChat contains templated prompts used by many users (for example
long prompt-generator templates whose fixed boilerplate dominates the text). Templates chain users
together, and NAT-shared IPs chain more. The likely result is one or a few very large partition
units. Each unit is assigned whole, so one giant unit can push its whole partition far from the
target share (P1A 40 %, each vault and OPEN 15 %), and the same happens inside P1A for
TRAIN / SELECTION / FINAL / WARMUP. Synthetic tests cannot show this; the design does not say what
to do.

## 2. Proposed rule (to be signed before clustering statistics are inspected)

**Acceptance (checked automatically before any manifest is written):**

- A1. No single partition unit holds more than **1 %** of all prompt units in the pool.
- A2. After assignment, every partition's realized share of prompt units is within **± 2 percentage
  points** of its target (P1A 38–42 %, each other partition 13–17 %).
- A3. Inside P1A, the same two checks apply to TRAIN / SELECTION / FINAL / WARMUP
  (unit ≤ 1 % of P1A; realized share within ± 2 points of 30 / 30 / 30 / 10).

**If A1 fails (pre-declared remedy, applied once, mechanically):**

- R-a (recommended). Every partition unit above the 1 % cap is **excluded from the pool-v1
  partitions entirely**: it goes to none of P1A / vaults / OPEN. Its prompt-unit count and its
  family composition (after labelling) are reported. Rationale: a unit that large is a template
  family, not independent prompts; keeping it whole distorts every share, and splitting it would
  break the leakage guarantee.
- R-b (alternative). Over-cap units go **whole into OPEN**, which is development data only and is never a
  FINAL set. This keeps the data usable but inflates OPEN and makes OPEN template-heavy.

**If A2 or A3 still fails after the A1 remedy:** stop, report the realized shares, and write a new
decision record. Shares are not tuned and the seed is not changed to make the check pass.

## 3. Pre-seal checks (must pass before vault manifests are written)

- C-1. A single tested entry point `seal_partitions(pool_path, clusters_path, out_dir)` hashes
  `pool.parquet` and `clusters.parquet` itself and checks that unit ids match exactly. It also checks
  that every `user_key` and every `cluster_id` lands in exactly one partition, applies A1–A2, and
  only then writes the manifests. No hand-written code at sealing time.
- C-2. **Near-duplicate recall** of the LSH pipeline is measured on a random 5,000-prompt sample of the
  pool by all-pairs exact Jaccard (≈ 12.5 M pairs). The number of true pairs ≥ 0.80 and the number
  missed by the pipeline are reported with an exact binomial 95 % CI. Results are reported; no
  threshold is changed because of them.
- C-3. `pool-manifest.json` records `clusters_sha256`, the near-dup parameters (k = 5, threshold 0.80,
  32 × 4 bands, prefilter 0.60), the pyarrow version, and the WildChat revision; its own SHA-256 is
  written into this record at sealing.
- C-4. Builds refuse to run unless the running pyarrow version equals the pinned one (26.0.1, `.venv-workload`).

## 4. Tokenizer pin and the sealed hash

`pool.parquet` contains `l_tokens`. Its token counts come from the Mac/MLX pins (transformers 5.17.0,
tokenizers 0.23.2, Jinja2 3.1.6), which are not verified against the vLLM 0.25.0 image. Re-pinning
after sealing would change `pool.parquet` and its SHA-256, but not the unit ids. Proposal: the seal
binds the **unit-id list and a digest of (unit_id, text)**, not the whole `pool.parquet` bytes;
`l_tokens` can then be recounted later without unsealing. L-bins are assigned only in Task 9, so
they come after any recount.

## 5. Sign-off

- Researcher: 2026-11-10, chat "Ký R-a" — remedy **R-a** (over-cap units excluded from all pool-v1 partitions, reported).
- Signed before any cluster or partition-unit statistic of the real pool was opened (the full clustering run was in progress, blind, at signing time).

## Sealing record (pool-v1, 2026-11-11)

C-3: R-a was superseded by option B2 (`docs/decisions/2026-11-10-paper1-partition-balance-amendment.md`). The `pool-manifest.json` SHA-256 is `6734830e15ff671fdf00bcbe9e4b84a7df36d42f768acf415e323a6da477d804`. The partition manifest SHA-256s are:

| Manifest | SHA-256 |
|---|---|
| P1A | `a80926f7…` |
| VAULT-B | `feac5de2…` |
| VAULT-P2 | `96b14e6f…` |
| VAULT-P3 | `84200aa7…` |
| OPEN | `68042461…` |

The full record is in the balance amendment's sealing section.

The sealing code is commit `5305131befc5bc7e978c7c70f5071142e6925065`. It is bound to the sealed manifests by a byte-identical re-seal; see the balance amendment.
