# Workload pool v1: pre-seal dry run, 2026-11-10

Engineering evidence (Mac, `.venv-workload`, pyarrow 26.0.1). This is not NVIDIA evidence. No partition manifest was written and nothing was sealed.

## Inputs

- `pool.parquet`: sha256 `ff42b791345051b332b85697c10b840bc315430919d5be717d9cd32f18169f05`.
  - 391,682 English first-turn prompt units from WildChat-1M rev `7d6490e4…`.
  - The rebuild with the Task 4b provenance code is byte-identical to the earlier build.
- `clusters.parquet`: sha256 `751af7d482f4d5ec39e1ac00bfa625fa160a0fb084ef68b4b93144ff88666e18`.
  - Settings: k = 5, threshold 0.80, 32 × 4 bands, prefilter 0.60.
  - Full run: 7,003.5 s, peak RSS 5.0 GB.
- Signed rule: `docs/decisions/2026-11-10-paper1-partition-acceptance-rule.md` (R-a).

## Files

- `precheck-dry-run.json`: output of `measure_recall(draw_sample(pool))` and `check_acceptance(unit_map)`.
- `clusters-summary.json`, `pool-summary.json`: copies of the run summaries.
- `SHA256SUMS`.

## Results

| Check | Result |
|---|---|
| Clusters / partition units | 258,358 / 64,171 |
| Largest near-dup cluster | 67,800 prompts, the "Midjourney prompt generator" template, 19,517 users |
| Largest partition unit | 100,213 prompts (25.6 % of pool), 21,105 users |
| A1 cap (1 % of pool) | 3,916 prompts; 5 units over the cap |
| Excluded under R-a | 121,734 prompts (31.1 %); 269,948 kept |
| A2 realized shares | P1A 0.4357, VAULT-B 0.1384, VAULT-P2 0.1554, VAULT-P3 0.1438, OPEN 0.1267 |
| A2 verdict | **FAIL**: P1A is +3.6 points and OPEN is −2.3 points off target |
| C-2 recall, 5,000 sample | 340,722 true pairs, 0 missed |

## Excluded units (R-a)

| Partition unit | Prompts | Users | Clusters | Largest cluster |
|---|---|---|---|---|
| pu:ca2e61b0ee9c73ac | 100,213 | 21,105 | 22,896 | 67,800 (Midjourney template) |
| pu:5545e0fe18b1e174 | 6,057 | 2 | 5,411 | 246 |
| pu:31223a04b86698f3 | 5,871 | 13 | 1,613 | 89 |
| pu:57e8cb262014b5be | 5,634 | 303 | 3,728 | 901 |
| pu:a44b25523ccaa8d7 | 3,959 | 3 | 3,548 | 11 |

Four of the five excluded units are not template families. They are heavy users: 2–13 hashed IPs with thousands of distinct prompts. One more unit is chained over 303 IPs.

## Caveats

### Recall

340,567 of the 340,722 true pairs lie inside the single Midjourney cluster. Only 155 pairs fall outside it, and none of those was missed. For those 155 pairs:

- the Clopper–Pearson 95 % lower bound is 0.976;
- that bound is optimistic, because the pairs are not independent;
- a pair also counts as found when the two prompts are joined only through other prompts, not directly.

The reported interval of [0.99999, 1] is therefore not meaningful.

### A2

The 1 % cap and the ±2-point tolerance were not calibrated against each other. With the kept unit sizes, the standard deviation of a hash-assigned share is about 1.79 points for P1A and 1.30 points for each 15 % partition. Under independence, a pass on every partition had a probability of roughly 0.43. The failure is therefore the expected behaviour of the rule, not bad luck with the seed.
