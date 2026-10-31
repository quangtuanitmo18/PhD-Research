# WP2-A design proposal: sequential Mac pilot with natural EOS

**Status:** APPROVED by the researcher in discussion on 2026-09-18; not an executed experiment.  
**Date:** 2026-09-18  
**Parent:** [Approved Paper 1 research design](2026-09-16-paper1-research-design.md).  
**Baseline:** [WP0/WP1 protocol](../protocols/protocol-v1.md), SHA-256 `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0`.  
**Prerequisite evidence:** [Tokenizer preflight](../../results/reports/2026-09-18-tokenizer-preflight.md).

This document proposes the first, bounded part of WP2. It supplements rather than replaces the parent design. This pilot does not change the protocol-v1 TOML, historical E0 bundles or main-platform sample targets. The parent research semantics were subsequently corrected by [P1-A01 (2026-09-20)](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md): matched admission-time oracle/online comparison and scenario-level queue prediction. That documentation amendment does not change this client-only pilot. Approval of this proposal is not a main-experiment protocol signature.

## 1. Objective and limits

Build and exercise a reproducible Mac pilot that checks prompt generation, observed token usage, sequential dispatch, warm-up accounting, failed-attempt retention, immutable storage and diagnostic reports across the agreed 4-by-3 token grid.

This pilot measures **client** completion time and client TTFT. It does not identify server waiting time or service time. All server timing, admitted-concurrency and queue-state fields remain null without qualified request-level telemetry. In particular, one outstanding client request does not prove server waiting time is zero.

The output is engineering evidence and a tested measurement pipeline, not a fitted `F_S`, a p99 result, queueing validation, proof of novelty, or evidence of NVIDIA performance.

## 2. Alternatives considered

| Approach | Consequence | Decision proposed |
| --- | --- | --- |
| A. Natural-EOS, sequential pipeline pilot first | Reuses the verified server path; exposes workload and logging defects without claiming output-length control | Recommended for WP2-A |
| B. Qualify fixed-length generation before any further pilot | Adds an EOS-control capability experiment and potentially a serving-adapter change before exercising the pipeline | Separate follow-on capability gate |
| C. Replace the serving engine now | Introduces a new model/runtime configuration and requires fresh E0/tokenizer qualification | Not needed for this phase |

Both natural-EOS and fixed-length experiments remain in the parent design. Choosing A changes their implementation order, not the final scientific requirement. WP2-A cannot close the entire WP2 package by itself.

## 3. Established facts informing this proposal

- Existing model: `mlx-community/Qwen2.5-3B-Instruct-4bit`, snapshot `4f83f8f146fdf28b512a06562b671d7af4fab457`.
- Installed server: MLX-LM 0.31.3, MLX/MLX Metal 0.32.2; tokenizer preparation: Transformers 5.17.0.
- All four fully formatted input lengths 64/256/1024/4096 were matched against actual server usage on 2026-09-18.
- In that check, an output cap of 16 produced 12 tokens for one prompt. A cap is not a fixed output length.
- The installed `mlx_lm/server.py`, `_is_batchable`, returns `self.model_provider.is_batchable and args.seed is None`. Supplying a generation seed changes the execution path in this version.
- The installed request parser accepts `max_tokens`, `logit_bias` and `seed`. We have not qualified an exact fixed-length mode. Finite EOS logit bias must not be represented as a mathematical guarantee of suppressing every stop condition.
- The current harness sends one user message, no tools, no custom template override and no per-request generation seed. The tokenizer counter matches that contract.

The installed source, not an assumed cross-version API, is the authority for these implementation observations. The upstream [MLX-LM server reference](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/SERVER.md) provides context; a future version requires a fresh capability check.

## 4. Proposed experimental configuration

| Field | WP2-A value |
| --- | --- |
| Model/runtime | Existing pinned Qwen/MLX configuration above |
| Input length | 64, 256, 1024, 4096, including the entire chat template |
| Maximum output length | 32, 128, 512 |
| Dispatch | Sequential closed loop; at most one outstanding client attempt |
| Generation | Natural EOS; temperature 0; no request-level `seed` |
| Workload seeds / run labels | 11, 29, 47 |
| Measurement attempts | 20 per token-grid cell per run label |
| Total planned measurement attempts | 4 × 3 × 20 × 3 = 720 |
| Prefix/prompt cache | Server prompt-cache capacity 0, as in the qualified tokenizer check |
| Client deadline field | 60,000 ms, engineering-only; not a scientific deadline grid |
| Per-attempt wall-clock limit | 120 seconds |
| Warm-up budget | Minimum 200 valid completions per run, with the stability gate below |
| Maximum warm-up budget | 400 attempts or 15 minutes, whichever is reached first |
| Total wall-clock budget | 45 minutes per run label, including warm-up |

These sample sizes and safety limits are **new proposed pilot settings**, not previously approved main-study constants. The main targets of 2,000 ordinary-cell completions and 10,000 tail-cell completions are not lowered.

Twenty is an attempt budget, not a success quota: failed measurement requests are retained and not silently replaced. Consequently 720 is the full planned measurement count, not a promised number of completed responses. There are at least 600 warm-up completions across three successful runs, so the minimum all-successful run series contains 1,320 requests before any warm-up extension. No duration is promised before measuring the grid.

Seeds select prompt variants and deterministic cell order. They are not sent to the model. Three run labels do not, by themselves, establish statistically independent hardware noise or repeatable GPU timing. Each run is conducted separately, with its own environment capture and warm-up.

The run is labeled `SEQUENTIAL_CLOSED_LOOP_PILOT`, never Poisson/open loop. Where the existing run schema requires `target_load`, use `1.0` only with `target_load_kind="outstanding_client_request_limit"` in the checksummed workload configuration. This value is a client concurrency limit, **not** utilization or an estimate of rho; statistical analysis must gate on the load kind.

## 5. Prompt generation and scope of evidence

Use locally generated, non-sensitive English text from two controlled synthetic task families:

1. Summarization of short observation notes.
2. Listing objects and properties stated in those notes.

For each input length and workload seed, prepare 20 variants: ten per task family. Reuse the same 20 underlying prompts across the three output caps, allowing paired descriptive comparisons within a run. Freeze prompt text, prompt IDs, family labels, complete-template token counts and SHA-256 values before contacting the model.

Include variant content early in the user text, not solely in a long common suffix. Construct notes to fit the target length using the pinned tokenizer; any final padding is recorded, bounded and rechecked by tokenizing the entire chat input. A generator that cannot reach an exact budget fails preparation rather than accepting an approximate length. Distinct prompt IDs must not disguise identical full text within a seed/length bank.

Each prompt is a single user message with no extra system message, tools or custom template parameters. Preserve `max_tokens` and observed output tokens separately. Do not select or discard prompts after looking at whether their outputs hit the cap. These two synthetic families do not establish representativeness of real user traffic or validate an online output-length predictor.

All artifacts have usage scope `PILOT_DEBUG`, excluded from final model-adequacy and test-set claims. Do not invent a random request-level train/test split for this small pilot. Protected main calibration/validation/test cells remain a separate preregistered choice before main data collection; they are not tuned using final NVIDIA outcomes.

## 6. Warm-up and measurement sequence

For each run label:

1. Verify the same pinned model/tokenizer/runtime, fresh environment evidence and valid earlier MLX E0. Freeze the exact pilot configuration and prompt-bank digests. Reject overwrite of an existing run ID.
2. Run warm-up sequentially using one separately identified 256-input-token reference prompt and output cap 32. Temperature is zero and prompt caching remains disabled. Warm-up IDs and records are distinct from measurement records.
3. After at least 200 valid warm-up completions, inspect the last two consecutive, nonoverlapping blocks of 20 attempts. Each block must contain 20 valid completions with reconciled tokens and finite client total time and TTFT.
4. For both client total time and TTFT, require `abs(median_new - median_old) / max(median_old, 1 ms) <= 0.10`. If either check fails, collect the next block of 20 and check again. Never exceed the 400-attempt, 15-minute or total-run budget. This is a reference-load stabilization heuristic, not proof of thermal equilibrium across all cells.
5. If warm-up does not pass, retain all evidence and stop that run as `WARMUP_NOT_STABLE`; do not proceed to measurement or loosen the threshold after inspecting results.
6. Measurement uses 20 rounds. Each round contains all 12 token-grid cells in a seeded shuffle, one distinct prompt variant per input length for that round. This interleaves cells over time rather than measuring every short request before every long request.
7. Retain all attempted requests, failures, timeouts and cancellations. A token mismatch or missing usage on a completed request stops further dispatch after recording the offending attempt. An ordinary HTTP failure is retained; three consecutive unsuccessful attempts stop the run. Explicit user interruption or a safety/time limit stops dispatch immediately.
8. Finalize a partial or complete immutable bundle. Undispatched requests remain in the planned-workload inventory and its accounting summary; they are not fabricated as failed network attempts.

Warm-up observations are excluded from measurement summaries, not deleted. The warm-up reference prompt is separate from the measurement bank. Request timestamps retain their actual clocks and UTC run times. No changes to power settings, system security, model weights or the installed serving engine are part of this proposal.

Capture power source/settings and any available OS thermal/performance warnings before and after each run. Stop or mark a run invalid if an explicit thermal warning is observed. Missing direct GPU temperature telemetry is reported as unavailable, not interpreted as absence of throttling. No unrelated user process is terminated automatically.

## 7. Implementation boundaries and data products

The implementation plan, written after design approval, should organize four independently testable deliverables:

1. **Pilot configuration and frozen prompt bank:** a pilot-specific configuration separate from `protocol-v1.toml`; exact-grid/seed validation; deterministic generation; checksum-verified, non-overwriting artifacts.
2. **Sequential pilot orchestration:** build `RequestSpec` values and reuse existing normalization through single-request `run_open_loop` calls, waiting for completion before the next call. Explicitly label the enclosing process closed-loop. Add bounded timeouts, warm-up evaluation, stop conditions and phase accounting without altering E3 scheduling semantics.
3. **Immutable storage and pilot-specific validation:** reuse `write_run_bundle`; persist phase/prompt/order/config metadata through checksummed workload references and run configuration. Preserve schema v1. Bind exact protocol, pilot config, prompt bank and environment digests. Do not repurpose the E0-specific readiness validator as a generic pilot acceptance test.
4. **Diagnostic report and gated live execution:** distinguish software tests, per-cell smoke checks and the full pilot; report attempted/completed/failed counts, token mismatches, EOS versus cap stops, client mean/median/range, warm-up exclusion and missing server metrics. Do not report p95/p99 or a deadline-reliability estimate from this pilot.

Candidate new module boundaries are `pilot_config.py`, `pilot_workload.py`, `pilot.py` and `pilot_report.py`, with focused tests. Existing `tokenization.py`, request/record types, backend and storage are reused. A minimal CLI entry point exposes prepare, dry-run inventory, smoke and run operations. No new production dependency, repository restructuring, schema migration, fitting framework or scheduler is proposed.

Warm-up/measurement phases and prompt provenance must remain reconstructible from immutable evidence even when a run stops midway. If that cannot be done within the existing bundle contract, revise this design explicitly before changing the schema; do not add unchecksummed sidecars to a finalized raw directory.

## 8. Execution gates and tests required

- **Design gate:** researcher approves this proposal, especially natural-EOS-first scope, sample budget and stabilization/stop rules. No full pilot runs before this gate.
- **Preparation gate:** deterministic prompt-bank/config checks pass; all four lengths and all three caps are represented; seeds and variants reconcile; missing/duplicate cells, changed hashes and output overwrites fail.
- **Software gate:** red/green tests cover the warm-up boundary, stability failure, exactly one outstanding attempt, timeout/cancellation retention, phase accounting, total time limits, stopping versus undispatched work, immutable publication, and client-only metric handling. Run the full existing test suite and Ruff.
- **Smoke gate:** one engineering-only attempt per grid cell with a separate smoke prompt bank and run ID (12 total); no warm-up or scientific inference. Verify full-template input usage, output within cap, timestamps, finalization and reporting. Preserve failures rather than narrowing the grid to successes.
- **Pilot gate:** run seed 11 first. Inspect engineering validity and actual runtime before running 29 and 47. Changes prompted by seed 11 create a new pilot configuration/version, preserve the earlier run and restart the series; they cannot be called the same frozen run series.
- **Handoff gate:** a pilot-specific validator agrees with the planned/attempted/retained/completed/undispatched counts, phase exclusions and checksums. The report states exactly which runs completed and which limitations remain.

No stage reports `QUALIFIED_MAIN`. Successful WP2-A evidence is labeled `PILOT_PIPELINE_VERIFIED` only. Fixed-length generation, controlled concurrency, NVIDIA telemetry, oracle/online fitting, M/G/1/FCFS evaluation and final held-out validation remain open work under the parent design.

## 9. Next steps after approval

Use the existing worktree and branch, preserve current uncommitted tokenizer/E0 artifacts, and write the task-by-task implementation plan under `docs/plans/`. Implement with test-first development and verification checkpoints. Do not stage, commit, merge, push, install a new engine, or launch a multi-hour unattended series as an implicit part of this design approval.

If the researcher instead requires fixed-length generation in the first pilot, select alternative B and qualify a concrete stop-control mechanism before drafting its execution plan. The main scientific scope is unchanged either way.
