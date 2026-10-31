# Mac/MLX engine-event software review

**Date:** 2026-09-26 (review corrections 2026-09-27)
**Design:** [P1-MEI-01](../../docs/specs/2026-09-23-mac-engine-event-instrumentation-design.md)
**Protocol:** [Mac/MLX engine-event protocol v1](../../docs/protocols/mac-engine-events-v1.md)
**Plan:** [Implementation plan](../../docs/plans/2026-09-23-mac-engine-event-instrumentation-implementation-plan.md)

## Review outcome

### Software implemented

Tasks 1–8 and their final correction wave passed independent software/source re-review on 2026-09-27. The first final reviews found seven Important integration issues and three Important handoff issues; those findings were corrected and independently rechecked rather than inferred from passing tests alone. This closes the software/source gate only and is not live authorization. The implementation covers the bounded recorder, validator, isolated-source preparation, identity bridge, frozen 4+24 collector, immutable artifacts and confirmation-gated launcher.

The software and exact patched-source paths have automated adversarial coverage for wrong/missing identity, duplicate IDs, UID reuse, incompatible versions, invalid event order, false queue witnesses, cancellation, missing flush, buffer overflow, source mismatch, malformed artifacts, path/symlink refusal, changed/disabled execution paths, timeout/interruption and atomic commit-point behavior.

### Authorized live-smoke outcome — 2026-09-27

Tasks 1–8 did not run a live workload; their tests remain software/fake-source evidence only. After separate authorization, exactly one bounded smoke was executed as `mei-a45f89a41dc5495ab4654076fdc79474`. The launcher exited 0 and its [canonical report](../../data/interim/mei-live-smoke-20260927-seed11-v1/live-run/reports/mei-a45f89a41dc5495ab4654076fdc79474-engine-events.json) recorded `ENGINE_EVENT_SMOKE_VERIFIED` with `reasons: []`.

The [raw bundle](../../data/interim/mei-live-smoke-20260927-seed11-v1/live-run/raw/mei-a45f89a41dc5495ab4654076fdc79474/) records 4 setup plus 24 smoke attempts: 28 attempted/terminal, 0 unresolved/undispatched, 196 events and 28 joins. Overflow/error counts are 0; the recorder is flushed and sealed; overlap and queued-while-active coverage are both observed; no timing invariant violation occurred; the server exited 0; and process/listener cleanup was confirmed. A fresh offline validation using a real `/private/tmp` report root exited 0 with `VERIFIED`; `SHA256SUMS` passed all 11 listed files.

This establishes only bounded engine-event instrumentation feasibility. It does not establish measured `W_engine`, `S_res` or `T_engine` as scientific results, a fitted service model, main-study evidence, Mac main qualification, a publication result, recorder-overhead acceptance, or authorization for a larger or second run.

### Overhead NOT_ASSESSED

Telemetry/recorder overhead remains `NOT_ASSESSED`. No recorder-on/off experiment or unmodified-engine comparison was executed. The 24-request smoke is not an overhead study, and no blank or implicit acceptance threshold exists.

### Mac not QUALIFIED_MAIN

The implementation and any later smoke remain `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`. Existing evidence stays `CLIENT_ONLY`; no legacy/client-only and new engine-event data are pooled, and no prior raw bundle is modified. Mac is not qualified for main collection or scientific timing use.

## Implemented semantics reviewed

- The engine queue begins at `ENGINE_ENQUEUED`; frontend queueing/tokenization/cache work is excluded and retained separately.
- Admission is the post-group-extension logical service boundary, not request receipt or physical GPU-kernel launch.
- Residence after admission includes sharing/scheduling interruptions and is not GPU time.
- Request-to-step membership is many-to-many; sparse step IDs intentionally omit unlogged steps and cannot reconstruct full batching trajectories.
- Admission `C_adm`/`Q_adm` are post-decision logical resident/waiting request counts, not client outstanding or GPU occupancy.
- Raw/HTTP/client counts are retained independently. For the pinned batchable path, control text is blanked but token responses are retained, so count equality (including EOS), input expectations, output cap and successful finish reasons are checked rather than deriving a filtered difference.
- Workload seeds select prompts/order only. No generation seed is injected.
- Successful engine finish and HTTP/client outcome remain distinct, including cancellation/disconnect after engine completion.
- Historical client-only records and new event evidence are never treated as measurements of the same target.

## Command and artifact review

Only safe help discovery is recorded in the handoff:

```bash
.venv/bin/paper1 mei-prepare --help
.venv/bin/paper1 validate-engine-events --help
.venv/bin/python experiments/run_mlx_event_smoke.py --help
```

The implemented interfaces are `mei-prepare`, confirmation-gated `mei-collect`, offline `validate-engine-events`, and the sole confirmation-gated full lifecycle script. No live invocation is documented without a real approved manifest, and no command starts all pilot seeds.

Immutable new bundles map server staging to `evidence/engine-events.jsonl`, `evidence/request-joins.json`, `evidence/instrumentation-manifest.json`, `evidence/execution-summary.json`, `evidence/recorder-health.json`, plus frozen preparation/workload and publication-status evidence. External JSON/Markdown reports bind the raw manifest digest. Missing artifacts remain visible and nonverified.

## Lifecycle ruling

The 900-second ceiling is an application-controlled lifecycle deadline covering owned offline workers, cleanup and atomic canonical-report commit. It is not a hard-real-time guarantee against an uninterruptible filesystem/kernel syscall or OS scheduling.

The canonical report is an atomic commit-point snapshot. A block before replacement cannot publish it. A snapshot committed before a later stall/signal is authoritative at that commit point only. Successful exit additionally requires worker acknowledgement and absence of an observed interruption/deadline failure. Consumers must require both the canonical report and successful launcher exit; a saved verified snapshot alone is insufficient.

## Fresh verification on 2026-09-26

The following are historical pre-final-review results, not verification of the 2026-09-27 corrections and not a passed independent gate. Fresh correction-wave results are recorded in the plan workspace's `final-fix-wave-report.md`.

- Full project pytest: `764 passed in 100.90s`.
- Ruff over `src tests experiments`: `All checks passed!`.
- `git diff --check`: exit 0, no output; this historical check did not cover the then-untracked protocol/report. The correction wave separately checks those files for whitespace, conflict markers, encoding and final newlines.
- Protected config hashes: both matched the approved pins.
- Five historical `SHA256SUMS` manifests: all five passed, covering 42 listed artifact files.
- Installed MLX-LM `server.py`/`generate.py` hashes: both matched the pinned originals.
- Original `wp2a-prepared-v1` inventory: all 17 manifest-listed files passed.
- New local Markdown links: 27 links across the three Task 8 documents passed.
- Three safe `--help` commands: all exited 0 without live execution.
- Worktree-root Graphify refresh: AST-only update completed for 124/124 code files, producing 2937 nodes, 6961 edges and 168 communities. Graphify reported saved-label drift; no semantic/LLM relabel was run.

Historical protected/source hashes at that checkpoint (the patch digest is superseded by the correction-wave report; installed source/configs/runtime remain unchanged):

```text
34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0  configs/protocol-v1.toml
1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc  configs/wp2a-mac-pilot-v1.toml
cdfcb4ac848636f9927851a0ec7a951584526530cb7832ba58049e4a9144db8b  .venv-mlx/lib/python3.12/site-packages/mlx_lm/server.py
270778ad53eaca55a8533d82e6752660fe5d2605c4aa0879b48a50a91f69345f  .venv-mlx/lib/python3.12/site-packages/mlx_lm/generate.py
02de362a6a7fbae0aa9faec77ee21b2c629f6248159d9786a70c83065bd5327a  experiments/patches/mlx-lm-0.31.3-engine-events.patch
ea78bb7174281d7cc10b8df06daa9eeeeedec0ff89b55bab83169ccee0f97931  src/paper1/engine_event_runtime.py
8c22be901e1381b513ea6b12b0b7958721fb5623130b2fd366f72259af6526f9  data/interim/wp2a-prepared-v1/manifest.json
```

The initial sandboxed Graphify attempt failed with `PermissionError: [Errno 1] Operation not permitted: 'graphify-out/.rebuild.lock'`. The same scoped command was rerun with approved write access and completed as reported above. This generated-graph mutation is separate from source/data integrity; it did not run external semantic labeling.

## Remaining limits and next gate

The separate authorization was consumed by the one completed 4+24 smoke above; it does not authorize any larger or second run. The completed smoke establishes only bounded engine-event feasibility and required coverage. It does not establish negligible overhead, Mac main-platform qualification, stationary performance, a scientific service CDF, main-experiment readiness or publication readiness. Overhead needs its own later approved design/manifest.
