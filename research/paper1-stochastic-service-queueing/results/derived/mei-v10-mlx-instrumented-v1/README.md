# V10 MLX instrumented timing export

This append-only table is `mlx-instrumented-v1` auxiliary Mac/MLX pilot evidence. It is not `QUALIFIED_MAIN`, is not an uncapped natural-output service-time distribution, and does not support a stationary queueing claim.

- Source root: `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/data/interim/mei-overhead-prepared-20261012-seed11-v10`
- Rows: 96 total: 24 `SETUP`, 24 measured sequential service candidates, 48 measured burst waiting candidates.
- Every row has a complete engine trace and a length-censored 32-token output.
- Provenance: `manifest.json` binds the V10 preparation/lifecycle/aggregate records, the six C reports and bundle manifests, exporter digest, and table digest.

Use `python -m paper1.mlx_instrumented_timing_export verify results/derived/mei-v10-mlx-instrumented-v1` before consuming this table. Do not append it to legacy `CLIENT_ONLY` records.
