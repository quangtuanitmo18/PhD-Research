# Release-check dry run: release assets v2 placeholder (2026-11-11)

Engineering evidence only (Task 12 plan, Task 9). No bundle was built, nothing was written under
`outputs/releases/`, no Docker or GPU was used.

- **Tree checked:** branch `feature/paper1-workload-pool`, parent commit `e449338`, plus the Task 9
  docs edits and the `scripts/sync_release_hashes.py` cascade that the `OPERATOR_HANDOFF.md` edit
  requires (release.json `f7c93364…0e49`, build_code_sha256 `ca9a1bd5…19b6`, 87 tracked files).
  The docs/evidence commit and the sync commit that follows it carry exactly this tree.
- **v2 block:** `environment/nvidia/release-assets-v2/manifest.json` is the `AWAITING_SLICE`
  placeholder (schema `2.1.0-placeholder`); no slice exists yet.
- **Commands and full output:** `release-check.txt` (run from
  `research/paper1-stochastic-service-queueing`, `PYTHONPATH=src`, main checkout `.venv` Python 3.12,
  `python -m paper1.nvidia_commands` = `paper1ctl`).

## Observed

| Run | Command | Exit | descriptor_verified | release_ready | workload_assets_v2_status | errors |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `release-check --release environment/nvidia/release.json --descriptor-only --offline` | 0 | true | true | AWAITING_SLICE | none |
| 2 | `release-check --release environment/nvidia/release.json --offline` | 2 | true | false | AWAITING_SLICE | `G2_PENDING_DOCKER_DAEMON_BUILD` |

- The report names the placeholder state clearly (`workload_assets_v2_status: AWAITING_SLICE`),
  with 87/87 files verified and no missing or mismatched file.
- `release-check` does **not** fail because of the placeholder: the descriptor-only check exits 0
  and reports `release_ready: true`. The plan's expectation that the dry run "must say so and exit
  non-zero on purpose" holds only for the reporting part. Run 2 exits 2 for an unrelated reason
  (no build receipt, G2 pending). The refusal for `v3` work sits in `init_campaign` (requires
  `ASSETS_BUILT`) and in `recount-slice` (exit 4 on the placeholder), not in `release-check`.
