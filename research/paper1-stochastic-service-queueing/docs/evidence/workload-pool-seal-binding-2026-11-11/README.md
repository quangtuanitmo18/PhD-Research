# Binding seal pool-v1 to the code commit (2026-11-11)

Seal pool-v1 was made at 00:25 MSK from uncommitted code (`data/processed/pool-v1/partitions/`, pool-manifest SHA-256 `6734830e…`).

The code was later committed as `5305131befc5bc7e978c7c70f5071142e6925065` on `feature/paper1-workload-pool`. That commit also adds the commit-recording seal guard and `verify_sealed`.

**Method.**

- `seal_partitions` was run from a clean worktree at that commit, with `code_state` guard on and pyarrow 26.0.1.
- Inputs were the same `pool.parquet` (`ff42b791…`) and `clusters.parquet` (`751af7d4…`).
- Output went to a scratch directory. It was deleted afterwards, so no extra copy of vault ids is kept.

**Result (verified by running):**

- The re-seal is byte-identical to the sealed files for `P1A.json`, `VAULT-B.json`, `VAULT-P2.json`, `VAULT-P3.json`, `OPEN.json`, `excluded-units.json` and `acceptance-report.json`.
- `pool-manifest.json` differs only by the added key `code_commit`; every other key and value is equal.
- The re-seal pool-manifest is kept here as `pool-manifest.reseal-5305131.json`.
- `verify_sealed` on the original seal passes: counts match, and no user_key or cluster_id spans buckets, including the excluded set.

**Conclusion.** The sealed pool-v1 manifests are exactly what commit `5305131` produces from the recorded inputs.
