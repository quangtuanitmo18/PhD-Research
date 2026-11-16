# Paper A slice audit

Schema: `p1a-slice-audit-v1`. Overall: **FAILED**.

| Check | Passed | Key counts |
|---|---|---|
| cardinality | yes | cell_count: 28; empty_count: 0; below_min: []; coverage_mismatches: [] |
| distinct_prompts | yes | distinct_prompts: 70074; duplicate_ids: 0; per_split: {"FINAL": 21365, "SELECTION": 20845, "TRAIN": 20818, "WARMUP": 7046} |
| cross_split_exact_dup | yes | spanning_texts: 0; missing_text: 0 |
| cross_split_near_dup | yes | cluster_id_span: 0; partition_unit_id_span: 0; user_key_span: 0 |
| partition_membership | yes | slice_prompts: 70074; not_in_p1a: 0; vault_overlap: {"VAULT-B": 0, "VAULT-P2": 0, "VAULT-P3": 0}; open_overlap: 0; excluded_overlap: 0 |
| sealed_inputs | yes | pool_sha256_matches: True; clusters_sha256_matches: True; pool_manifest_sha256: NOT_CHECKED |
| token_recount | yes | recounted: 70074; mismatches: 0; out_of_bin: 0; missing_in_pool: 0 |
| transformers_recount | yes | status: NOT_INSTALLED |
| context_limit | yes | limit: 8192; violations: [] |
| fixed_length | NO | status: PRESENT; blocks: 28; entries: 1582; blocks_below_needed: 0; source_split_violations: 0; duplicate_prompts_in_block: 4; source_split: PER_BLOCK; status_counts: {"EXACT_FIT": 1582, "INFEASIBLE_MIN_OVERHEAD": 0, "SEARCH_BUDGET_EXHAUSTED": 7706, "TOKENIZER_UNAVAILABLE": 0}; recount_mismatches: 0; prefix_violations: 0; source_not_in_p1a: 0 |
| bindings | yes | matches: {"clusters_sha256": true, "engine_lengths_sha256": true, "p1a_sha256": true, "pool_manifest_sha256": true, "recount_manifest_sha256": true}; missing: [] |
| rederivation | yes | status: REDERIVED; cells_match: True; split_of_unit_match: True; coverage_match: True; differing_cell_keys: 0 |

## Failures

- fixed_length

## EMPTY (family, L) cells (0)

- none

## Context limit (L bin upper edge + M)

- 32, M=16: 58
- 64, M=32: 117
- 64, M=1024: 1109
- 128, M=64: 234
- 256, M=128: 469
- 1024, M=256: 1621
- 2048, M=512: 3242
- 4096, M=512: 5973

## transformers recount

Status: `NOT_INSTALLED`.

## Open items

- transformers recount NOT_INSTALLED: l_tokens were recounted only with the injected counter; a transformers recount is still open.
- pool-manifest.json SHA-256 not anchored (allow_unanchored=True, no expected value given): pair this audit with verify_sealed against the recorded pool-manifest SHA-256 (see provenance.json).
