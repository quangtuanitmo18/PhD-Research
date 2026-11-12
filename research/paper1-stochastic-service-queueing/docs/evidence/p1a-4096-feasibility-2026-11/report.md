# Step-4 report: feasibility of the 4096 mark and the MIX1 share base — 2026-11-11

**Status: REPORT, not a decision.** Numbers computed on 2026-11-11 from the sealed pool
(`data/interim/pool-v1/pool.parquet`, sha `ff42b791…`; `clusters.parquet`; `P1A.json`,
`excluded-units.json`) with the production `balanced_assign` (split shares 30/30/30/10, seed
`paper1-p1a-v1`). No labels exist yet; no FINAL prompt text was read; no vault was inspected.
The family numbers in §2 are a keyword proxy on TRAIN + SELECTION text only and will be replaced
by the labeller's output.

## 1. Prompts available at the 4096 mark (P1A, bin 3072–5461 Qwen tokens)

| Split | Prompts | Distinct partition units | Largest unit |
|---|---|---|---|
| TRAIN | 258 | 114 | 22 (9 %) |
| SELECTION | 283 | 123 | 36 (13 %) |
| FINAL | 292 | 123 | 21 (7 %) |
| WARMUP | 133 | 49 | 28 (21 %) |

For comparison, bin 2048 (1536–2730): TRAIN 683, SELECTION 776, FINAL 836. Effective n at 4096 is
healthy (no single unit above 13 % of a split); the constraint is the raw count.

Tokenizer gate (record 2026-11-11, rule R3) exposure is negligible here: in the whole pool, 4 of
3,890 in-bin prompts sit within one token of a 4096 edge, 19 within five.

## 2. Family mix at 4096 (proxy, TRAIN + SELECTION, 541 prompts)

| Proxy | Prompts | Share |
|---|---|---|
| F4? (code fences / code keywords) | 210 | 39 % |
| unclear | 145 | 27 % |
| F3? (write / story / continue / character) | 83 | 15 % |
| F1? (question / extract / classify) | 55 | 10 % |
| F2? (translate / summarize / rewrite) | 45 | 8 % |
| F5? | 3 | 1 % |

Per split that is roughly: F4 ≈ 100, F3 ≈ 40, F1 ≈ 26, F2 ≈ 21, F5 ≈ 1–2, before OTHER is
removed. **H1 needs three families with ≥ 64 prompts in each of TRAIN, SELECTION and FINAL at the
4096 mark, i.e. ≥ 192 of ≈ 258–292 prompts per split concentrated in three families.** On the
proxy only F4 clears 64; F3 might if most "unclear" prompts resolve to it; F1, F2 and F5 do not.
Expected outcome: **one, at most two, non-EMPTY families at 4096 → H1 fails at that mark and
falsification rule F1 applies** (rebalance before any GPU run, log the change; if still failing,
drop the affected cells and report).

The risk is structural, not a sampling accident: long WildChat first turns are mostly pasted
code or documents, and the design already foresaw this ("EMPTY cells (e.g. F4/F5 at 4096)" in
the risks table; long-context source G-LIC for F1/F2).

## 3. Options under F1 (for the researcher; none chosen here)

| Option | Effect on counts | Cost / caveat |
|---|---|---|
| A. Accept: 4096 mark with the non-EMPTY families only (likely F4; F3 if it clears 64); report EMPTY cells; MIX1/MIX2 at 4096 renormalize over what is non-EMPTY | none | H1 as pre-registered is rejected at the 4096 mark; MIX at 4096 degenerates to one or two families; no new data, no Category B change beyond the F1 log entry |
| B. Add the long-context source for F1/F2 (plan Task 1 gate G-LIC, pending) | fills F1/F2 at 4096 with non-WildChat items labelled `BENCHMARK`/`longctx` | needs license verification and a download approval; mixes a second source into one mark only (state in threats) |
| C. Widen the 4096 bin to 2731–7680 (fill the gap below 3072 and the headroom up to max_model_len − M) | TRAIN 471 / SELECTION 470 / FINAL 444 (from 258 / 283 / 292) | Category B (bin definition); ± 25 % symmetry broken; still unlikely to lift F1/F2/F5 above 64 given the proxy shares (≈ ×1.8) |
| D. Lower MIN_PROMPTS for the 4096 mark only (e.g. 32) | F3 and perhaps F1 become non-EMPTY | Category B; weakens per-cell precision; prompts in a 32-cell are re-served more often per run |
| E. Family merge at 4096 only (F1 + F2, F3 + F5) | may reach three cells: F4, F1∪F2 (≈ 47 per split: still short), F3∪F5 | Category B; merge order was pre-declared for the kappa gate, not for coverage; a merged cell is not comparable with the same families at other marks |
| F. Drop the 4096 mark from MIX1/MIX2 (three marks) | avoids a degenerate mark | Category B; changes `UNIFORM_4_MARK_MIX1` used by CAP-CAL; the 4096 NATURAL_EOS/FIXED_LENGTH cells can stay |

Observation, not recommendation: A and B are the only options that keep the pre-registered bins
and thresholds; B is the one the design already wrote down for exactly this case.

## 4. MIX1 shares: before or after the c* unit-cap exclusion

Facts:

| Set | Prompts | Partition units | Notes |
|---|---|---|---|
| Kept pool-v1 (5 partitions) | 230,307 | — | the sampling frame of every slice |
| Excluded by c* (B2) | 161,375 | 29 | one unit holds 100,213 prompts (Midjourney template chain) = 25.6 % of the pre-exclusion pool; the rest are heavy users |

Bin shares differ sharply: the excluded set has 26.8 % of its prompts in the 1024 bin against
4.1 % in the kept pool, and 5.8 % in the 32 bin against 22.5 %.

Consequences of each reading of "the whole pool":

- **Before exclusion.** Family weights would be set to a large degree by a single user's template
  chain (one family, probably F3 under instruction-v1) and by 28 heavy users, i.e. by prompts that
  can never appear in any slice. It also requires labelling 161 k more prompts (+111 M tokens, about
  +120 % of the labelling run).
- **After exclusion.** Weights describe the same population the slice is drawn from; shares and
  sampling frame are consistent; the bias of excluding templated and heavy-user traffic is already
  recorded as a threat to validity (balance amendment §5) and applies to MIX1 in the same words.

Two wording points for the record that freezes MIX1, whichever base is chosen:

1. Define "pool" explicitly as kept pool-v1 (all five partitions, labels of vaults allowed by vault
   rule 5) or as P1A + OPEN (available earlier; statistically equivalent under the balanced random
   partition). Freeze which.
2. The design's shares are pool-wide, then renormalized per mark over non-EMPTY cells. At the 4096
   mark (§2) that renormalization may leave one family; §3 decides whether that is acceptable.

## 5. Not verified

- Family proxy is a keyword heuristic; the labeller may move "unclear" and "F3?" prompts
  substantially. The conclusion in §2 depends only on F4 dominating and F1/F2/F5 being rare, which
  the proxy shows with wide margins.
- Counts after OTHER removal and after the tokenizer recount (R3) will be lower than §1.
