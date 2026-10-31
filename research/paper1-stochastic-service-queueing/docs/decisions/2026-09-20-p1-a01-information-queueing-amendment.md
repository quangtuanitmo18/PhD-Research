# P1-A01 — Prediction information and queueing boundaries

**Date:** 2026-09-20
**Status:** Documentation correction authorized by the researcher in this discussion and applied for review; main-platform qualification and researcher/supervisor experimental signature remain pending.
**Authority:** [Amended research design](../specs/2026-09-16-paper1-research-design.md), with the [human-readable protocol record](../protocols/protocol-v1.md). This record explains the change; the design specifies its mathematical contracts.

## Decision

Retain the original Paper 1 scope: stochastic service characterization and queueing prediction for a fixed, normally operating LLM service. Correct information leakage and under-specified propagation rather than adopting a new per-request prediction subsystem.

The researcher authorized this correction after comparing the existing spec with the proposed oracle/admission/arrival architecture. This is not evidence of a supervisor's approval, demonstrated accuracy, novelty, publishability or permission to run experiments.

## What was wrong and what changed

| Issue in the earlier wording | Correction |
| --- | --- |
| An arrival-online formula held actual admission state fixed | Admission-online service model with an explicit information boundary; individualized arrival forecasting is deferred |
| RQ3 mixed actual-output knowledge with future-state knowledge | Compare oracle and online on identical admission records and identical non-output features |
| Output-length mixture silently dropped state conditioning | Exact mixture uses `p(N given X,Z_adm)`; dropping state is a tested, documented approximation |
| Queue composition looked like an unconditional convolution | State the exact conditional total-probability identity separately from the reduced-state approximation |
| FCFS could be interpreted as concurrent batching | Preserve Q1-serial; define a separate gated Q1-state contract with capacity, admission and event semantics |
| Replay or an iteration simulator could be called ground truth | Direct held-out engine measurements remain Q2; replay is diagnostic and Model B is a separate prediction model |
| Nominal load could be confused with M/G/1 utilization | Distinguish the scenario capacity-based load index, serial `rho_0` and measured GPU utilization |
| A service-fit failure seemed to prove a batching mechanism | Separate measurement, output-length, support, admission-rule and dependence errors before escalation |
| A final-test failure could trigger model selection on the same test | Escalate on development/selection data; redesign after final testing requires a fresh test set |

## Locked research interpretation

- **RQ1:** conditional service distribution and qualified admission-state effects.
- **RQ2:** scenario-level queue predictions, including waiting, latency tails and deadline completion.
- **RQ3:** matched admission-time oracle/online accuracy difference; actual length is the only extra oracle feature.
- **RQ4:** adequacy and failure regions of explicitly named request-level approximations.
- Start with input/output characteristics and admitted concurrency; queue length is an ablation candidate, not a forced predictor.
- Workload/generation settings fixed by the experiment remain recorded constants, not unnecessary fitted dimensions.
- State-dependent length independence, sufficiency of admission state, and independence of simulated service draws are assumptions to check, not probability theorems.
- Service CDFs fitted to successful uncensored completions do not alone identify all-attempt deadline success.
- E5 external validation stays in scope. Model B/C activation still requires the documented development-data gate.
- A scalar mean estimate does not define a tail distribution. Baseline information and uncertainty treatment must be comparable.

## Q1 and the implementation boundary

Q1-serial is fully defined as a single-server, non-preemptive FCFS baseline with an isolated service distribution. Under Poisson arrivals and IID workload marks, its simulated mean must agree with the Q0 M/G/1 formula within Monte Carlo uncertainty.

Q1-state is an explicitly approximate concurrent request-level candidate. Its minimal algorithm uses fixed resident capacity `K`, FCFS admission, departure/arrival/admission tie order and one duration draw per admission with no subsequent resampling. This does not model token-level resource sharing. Its activation requires qualified request-state telemetry and a frozen calibration-based `K`/feature/support contract, not a retrospective fit to final results.

The current code implements neither Q1 nor statistical fitting. This amendment does not authorize implementing Q1-state now. If this approximation cannot be qualified or validated, report the limitation or follow the Model B decision gate; do not manufacture a successful queue-level claim.

## Unchanged artifacts and scope

| Artifact | Preserved condition |
| --- | --- |
| `configs/protocol-v1.toml` | SHA-256 `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` |
| `configs/wp2a-mac-pilot-v1.toml` | SHA-256 `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc` |
| Schema v1 and current runtime | No new columns, changed parser or new scientific validator |
| Seeds, token grids, sample targets, numerical adequacy limits | Unchanged |
| Historical E0/tokenizer evidence and raw runs | Not rewritten or reinterpreted as scientific qualification |
| WP2-A 12-cell smoke and full-pilot budgets | Unchanged; no live execution from this document edit |
| Papers 2 and 3 | Degradation/recovery and workflow composition remain outside Paper 1 |
| Git state | No stage, commit, merge, push or worktree relocation |

The protocol record is amended documentation, not an unchanged historical snapshot. A main run must reference the exact amended design, this amendment and its signed manifest as well as the TOML digest. The TOML alone does not capture scientific semantics. Before applying this amendment, the research-design file had SHA-256 `738038071311fb8d3559e4512d48a09d6b513440e4531042b539bbe8a72a1d6f` and the protocol-record file had SHA-256 `31dc2e3b610fa86a4849fcd5da435d4f7cc28c8ac1fa77fa82c3934deeefcf6d`.

## Main-study gates still requiring concrete evidence

These are deliberate configuration/measurement gates, not blanks to fill with invented values:

1. **WP3 measurement and sampling:** pin the platform/engine, qualify engine queue/first-schedule/finish events and request-attributed state; freeze offered-load calibration, finite budgets, splits, censoring rules and precision criteria.
2. **WP4 service fitting:** freeze features, generation strata, discrete output-length estimator and the matched oracle/online comparison. Demonstrate state support; diagnose transport from closed-loop to open-loop conditions using separate development runs if needed.
3. **WP5 propagation:** freeze Q0/Q1-serial and any activated Q1-state configuration, including `K`, admission/event rules, out-of-support handling, failure assumptions and uncertainty procedure.
4. **Model-selection gate:** use development runs for escalation and preselect its improvement metric. Section 16 makes the earlier "roughly 10%" alternative precise and disallows choosing a winning metric after results are seen; it does not alter the TOML adequacy limits.
5. **Final validation:** compare to untouched Q2 measurements; report supported, failed and inconclusive regions; retain bursty/trace and E5 evaluation. If redesign follows test inspection, version it and reserve new test data.

The initial scope does not require a joint future-state predictor, a KV-cache predictor, a live admission controller, or a direct black-box arrival-to-latency model.

## Verification scope

For this documentation change, check RQ alignment, formulas and stated assumptions, local links, unchanged executable/config/raw hashes and compatibility with existing protocol tests. These checks can establish document consistency and preserved software contracts, not scientific accuracy.

Future numerical implementation checks must cover:

- normalized discrete length mixtures and the fixed-length point-mass limit;
- rejection of features unavailable at the declared prediction time;
- matched oracle/online scoring on the same records;
- Q1-serial event accounting, `T=W+S` and stable-case agreement with Q0;
- Q1-state's `K=1` reduction under an isolated state-independent kernel, capacity limits, simultaneous-event semantics and internally generated state;
- prohibition of substituting held-out outcome traces for predictive inputs;
- explicit inconclusive results for inadequate tail precision or unidentified censoring.

These are future acceptance cases, not newly implemented tests or claims that such models already pass.

### Checks executed for this amendment

- Existing software suite: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider` — 445 passed in 109.84 seconds; no test cases were added.
- Existing static checks: `.venv/bin/ruff check --no-cache src tests experiments` and `git diff --check` passed after the documentation review corrections.
- Document audit: seven amended/linked documents, 20 local links, four exactly matched RQs, math-delimiter balance and obsolete-active-wording checks passed.
- Before/after SHA-256 inventory: 58 files across `src/`, `tests/`, `configs/`, historical `data/raw/` and the historical E0 environment directory were byte-identical.
- No live model, smoke, full pilot or main experiment was run. Existing unrelated worktree modifications were retained; nothing was staged or committed.

These are software/document checks, not validation of the scientific models.

## Sources and mathematical status

- [Orca, OSDI 2022](https://www.usenix.org/conference/osdi22/presentation/yu) describes iteration-level scheduling; it supports the need to distinguish a request-level approximation from actual iteration scheduling.
- [vLLM request metrics implementation](https://github.com/vllm-project/vllm/blob/main/vllm/v1/metrics/stats.py), consulted 2026-09-20, is an upstream context source. An exact pinned-version inspection and real telemetry qualification remain required.
- Conditional mixture and total-probability decompositions in Section 7 are standard identities with consistent conditioning. Their reduced-state use and Q1-state dynamics are research approximations requiring validation, not claimed mathematical novelty.
