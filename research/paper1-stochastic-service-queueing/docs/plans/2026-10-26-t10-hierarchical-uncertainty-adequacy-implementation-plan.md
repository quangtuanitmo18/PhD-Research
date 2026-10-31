# T10 Hierarchical Uncertainty and Adequacy Gates — Implementation Plan

> **For agentic workers:** Use `superpowers:subagent-driven-development` or
> `superpowers:executing-plans` when available. Execute T10.0–T10.6 sequentially,
> using RED → minimal change → GREEN. A separate reviewer checks the statistical
> method, decision rules and freeze binding. If skills are unavailable, follow this
> explicit process without installing plugins. No stage/commit/push.

**Goal:** Replace the pooled block bootstrap, uncertainty-free point labels and the
`min(gain)`-as-CI Model B gate with a frozen, hash-bound evaluation contract:
paired hierarchical resampling (whole runs, then consecutive within-run blocks),
interval-based PASS/FAIL/INCONCLUSIVE decisions per metric and per queue model,
tail-precision and censoring rules, a predeclared near-zero convention, and a
paired cluster-resampled Model B escalation gate on SELECTION runs.

**Architecture:** Keep the accepted T8 freeze/CRPS and T9 moments/S0/queue
machinery. Add a pure stdlib module `analysis/main/uncertainty.py` (no imports from
`service_model`/`evaluate`) for run/block structures, paired resampling, interval
summaries, decision rules and the `UncertaintyPolicy` payload validator. Bind the
policy into the existing v2 `evaluation_policy` (so it is part of
`manifest_sha256` and checked before FINAL is read). `evaluate.py` computes
per-run estimands, cell (equal-run) estimands, intervals and labels, and emits
report schema v3 only when an uncertainty policy is frozen; T9-only manifests keep
producing v2 with `PENDING_T10`.

**Tech stack:** Existing Python 3.12 harness, dataclasses, stdlib `math`, `random`,
`hashlib`, `statistics`; pytest/Ruff; existing uv lock. No new runtime dependency
(no NumPy/SciPy in `analysis/main`, preserving `/usr/bin/python3` executability).

**Spec:** [Master remediation plan, T10](2026-10-16-paper1-nvidia-review-remediation-plan.md)
(R16, R19, R20), [research design §§13–16](../specs/2026-09-16-paper1-research-design.md),
[rental runbook §§ completion targets, evaluation freeze proposal (lines ~137, 181, 212, 381–385)](../specs/2026-10-13-paper1-nvidia-rental-runbook.md),
[T9 plan](2026-10-26-t9-queue-moments-baselines-implementation-plan.md),
T9 reports in `results/reports/nvidia-remediation-v1/t9-*`.

**Status:** PLAN_READY_FOR_REVIEW, 2026-10-26. Not an implementation or
verification claim.

**Prerequisites (hard):**

1. T9 accepted by the external reviewer (round-3 fix `task-t9-r2-to-r3.diff`).
   T10.0 snapshots the *accepted* T9 tree; if T9 is not accepted, stop.
2. Decisions **D1–D10** (§8) approved or amended. T10.0–T10.1 may proceed under
   the recommended defaults; T10.2 onward needs the decisions it uses.

## 1. Location, authority and boundaries

```text
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing
```

- Preserve all unrelated changes, raw data, historical Mac results and accepted
  T1–T9 evidence. Snapshot before editing; never use reset/cleanup.
- No real FINAL/sealed-final reads, fitting, scoring or threshold tuning. All
  fixtures are synthetic and labeled `OFFLINE_SYNTHETIC`.
- No GPU/server run, Docker build/push, model download, provider operation,
  network-dependent tests, Git staging/commit/push, or automatic T11 start.
- Keep `G0 SAFE_BLOCKED`, G2 and G5 pending. A synthetic PASS is not scientific
  acceptance; `validation_scope.scientific_acceptance` stays `false` in T10
  (G5 is decided later with real data, T12).
- Do **not** change: adequacy thresholds of research design §16 (mean 10 %,
  p95 15 %, p99 20 %, deadline absolute 0.05); service families, fitting, feature
  transforms, length model, splits, workloads/seeds/schedules, selection/tie rules,
  CRPS algorithms, S0 rules, queue simulators, MC policy (D1–D6 of T9).
- **Read-only (byte-identical at handoff):** `analysis/main/probability_scores.py`,
  `analysis/main/length_model.py`, `analysis/main/queue_models.py`, T7 accepted
  files, all 8 protected historical checkpoints.
- `analysis/main/service_model.py` may change **only** to (a) build an
  evaluation policy containing `uncertainty_policy` and (b) validate it in
  `_validate_freeze_context`. No other edits.
- **Excluded:** Model B implementation, E6/iteration telemetry, manuscript/README
  edits (T11), release acceptance (T12), any new experiment.
- Maximum three review/fix rounds across T10; rounds 2–3 inspect only fix deltas.
  An unresolved round-3 blocker stops implementation for an approach decision.

## 2. Current defects, ownership and interfaces

Inspected behavior at the T9 round-3 tree:

| ID | Defect | Location | Consequence |
| --- | --- | --- | --- |
| T10-D1 | Pooled block bootstrap: all bundles' 100-request blocks pooled and resampled IID, ignoring run identity (R16) | `evaluate.py:1163-1178` | Interval too narrow: 3 runs constant 1/1/10 → about `[2.5, 5.5]` instead of whole-run `[1, 10]` |
| T10-D2 | `bootstrap_ci["mean_total_s"]` still exposed (alias of the legacy pooled CI) | `evaluate.py:1283-1286` | Consumers can mistake the invalid pooled CI for the cell CI |
| T10-D3 | No uncertainty on any per-stratum error; adequacy is `PENDING_T10` everywhere | `evaluate.py:1199-1203` | No adequacy decision possible |
| T10-D4 | No tail-count or p99 precision rule; no censoring rule for quantiles/means (R19) | `evaluate.py` | A p99 from a 10k pooled sample would look adequate without precision |
| T10-D5 | Model B gate uses per-request ratios with a `1e-9` floor, reports `min(gain)` as `ci_lower_bound`, accepts flat vectors without run identity (R20) | `evaluate.py:1343-1361` | Tiny baselines inflate the gain; the "CI" is not an interval; clusters ignored |
| T10-D6 | Near-zero handling is a T9 point-error guard (`abs(observed) < 1e-3`) with no approved tolerance | `evaluate.py:85-114` | No predeclared absolute criterion for waiting-time references |
| T10-D7 | No interval-coverage (80 %/90 %) metric for the online service predictive distribution | `evaluate.py` | "Acceptable calibration" of research design §16 untested |
| T10-D8 | Cell quantile estimand is an implicit equal-run mean of per-run quantiles (open item from T9 round 3) | `evaluate.py:478-531` | Predicted vs observed cell quantiles must use one declared estimand |
| T10-D9 | Evaluation parameters (B, seed, block size, CI level, tolerances) are not frozen into the manifest | `service_model.py` `evaluation_policy` | Could be changed after seeing FINAL |

Ownership:

| File | T10 responsibility |
| --- | --- |
| `analysis/main/uncertainty.py` (new) | `UncertaintyPolicy`, run/block construction, `hierarchical_indices`, paired multi-statistic bootstrap, percentile intervals, diagnostics, decision rules (`classify_interval`, tail precision, censoring, cell labels), Model B gate core |
| `analysis/main/evaluate.py` | Per-run and cell estimands, paired statistic callables, online mixture quantile (coverage), report v3, rewritten `check_model_b_escalation_gate`, renderer v3, v1/v2 compatibility |
| `analysis/main/service_model.py` | `build_t10_evaluation_policy(...)` and `uncertainty_policy` validation in `_validate_freeze_context` only |
| `tests/analysis/test_uncertainty.py` (new) | Resampling, intervals, decision rules, policy validation |
| `tests/analysis/t10_fixtures.py` (new) | Synthetic run/block datasets and independent oracles only |
| `tests/analysis/test_evaluation.py` | v3 integration, pre-FINAL freeze guard, Model B gate replacement |
| `tests/analysis/test_service_models.py` | Freeze binding/tamper tests for `uncertainty_policy` |
| `src/paper1/nvidia_release.py` | Add `analysis/main/uncertainty.py` to `REQUIRED_RELEASE_SOURCE_FILES` (new production module) |
| `environment/nvidia/release.json` | Regenerate; keep all pending live gates |
| `docs/plans/2026-10-16-...-remediation-plan.md` | Link this plan from T10 (in T10.0, after T9 acceptance); tick boxes only for demonstrated results (T10.6) |
| `results/reports/nvidia-remediation-v1/t10-*` | Baseline, statistical validation, review, results, limitations |

### 2.1 Public API contract

```python
# uncertainty.py — pure, stdlib only, no IO, no imports from analysis.main.*
@dataclass(frozen=True, slots=True)
class UncertaintyPolicy:                  # §4; to_payload()/from_payload(); strict validation
    ...

@dataclass(frozen=True, slots=True)
class RunBlocks:
    run_id: str
    cell_key: tuple[str, ...]
    blocks: tuple[tuple[int, ...], ...]   # disjoint, consecutive record indices, in run order

def build_run_blocks(run_id: str, cell_key: tuple[str, ...], ordered_indices: Sequence[int],
                     *, block_size: int, group_keys: Sequence[str] | None = None) -> RunBlocks
def derive_bootstrap_seed(base_seed: int, *parts: str) -> int          # SHA-256[:16] → int

@dataclass(frozen=True, slots=True)
class Resample:
    draws: tuple[tuple[str, tuple[int, ...]], ...]   # (run_id, sampled block positions); one entry per drawn run

def hierarchical_indices(run_block_indices: Sequence[RunBlocks], *, seed: int,
                         repetitions: int) -> tuple[Resample, ...]
def expand(resample_draw: tuple[str, tuple[int, ...]], runs: Mapping[str, RunBlocks]) -> tuple[int, ...]

@dataclass(frozen=True, slots=True)
class IntervalSummary:
    point: float | None
    lower: float | None
    upper: float | None
    level: float
    n_clusters: int
    n_requested: int
    n_usable: int
    degenerate: bool
    flags: tuple[str, ...]                  # FEW_CLUSTERS, LOW_USABLE_RESAMPLES, DEGENERATE_UNCERTAINTY, ...

def paired_bootstrap(runs: Sequence[RunBlocks],
                     statistics: Mapping[str, Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]],
                     *, policy: UncertaintyPolicy, seed: int) -> dict[str, IntervalSummary]
def classify_interval(summary: IntervalSummary, *, lower_bound: float, upper_bound: float,
                      policy: UncertaintyPolicy) -> tuple[str, tuple[str, ...]]   # PASS/FAIL/INCONCLUSIVE + reasons
def combine_metric_labels(labels: Mapping[str, str]) -> str   # ADEQUATE_IN_DECLARED_REGION / NOT_ADEQUATE / INCONCLUSIVE
def model_b_gate(per_run_blocks_a: ..., per_run_blocks_b: ..., *, policy: UncertaintyPolicy, seed: int) -> Mapping[str, Any]

# service_model.py
def build_t10_evaluation_policy(*, deadlines_s, queue_policy, uncertainty_policy) -> dict[str, object]

# evaluate.py
def check_model_b_escalation_gate(selection_evidence: Sequence[Mapping[str, Any]], *,
                                  policy: UncertaintyPolicy) -> dict[str, Any]
```

`statistics` callables receive the expanded resample (list of `(run_id,
record_indices)`) and must apply the **same** indices to measured and predicted
arrays; all metrics of one cell are evaluated on one shared index set per
repetition (pairing is structural, not by seed coincidence). A callable returns
`None` when its estimand is undefined on that resample; such repetitions count as
unusable for that metric.

## 3. Estimands and resampling contract

### 3.1 Units of resampling

- **Cluster = run** (one FINAL replicate). Runs are never pooled before
  resampling. A cell is `(model_id, stage, cell_id, generation_mode,
  arrival_mode, regime/rho_nominal)`; runs from different cells in one call raise.
- **Block = consecutive records within a run**, ordered by `attempt_index`
  (planned order), size `b = 100` (primary), sensitivity `b ∈ {50, 200}`.
  Non-overlapping blocks; the last block may be partial and keeps its true size.
  If the raw schema carries a sibling-burst/group key, a block boundary never
  splits a group (block extends to the group end); a non-contiguous group raises.
  T10.0 inspects the actual FINAL record schema: if no such key exists, record
  that fact and use plain consecutive blocks — do not invent a key.
- **Repetition:** draw `k` runs with replacement from the cell's `k` runs; for each
  drawn run draw `m_r = number of blocks of that run` block positions with
  replacement. Duplicate drawn runs are independent draws (distinct entries).
- **Order invariance:** runs are canonicalized by `run_id` before drawing, so
  input order does not change results. Duplicate record indices across blocks,
  empty runs, missing/blank `run_id` raise.
- **Seeds:** `seed = derive_bootstrap_seed(20261013, cell_id, f"b={b}")`, so
  adding cells does not perturb other cells; every metric in the cell shares it.
- **Repetitions:** `B = 2000` (primary and sensitivity).

### 3.2 Per-run and cell estimands (decision D2)

For each run `r`, compute the per-run estimand on the (resampled) record set:
mean, p95, p99 of `W` and `T_server`, deadline probabilities, service-mean pairs,
coverage indicators. Within a run, records are request-weighted. The **cell
estimand is the equal-run mean of per-run estimands**, for both predicted and
observed, e.g. `cell_p99_T = (1/k) Σ_r p99_r`. Field names say so explicitly:
`equal_run_mean_p99_total_s`. This resolves the T9 round-3 open item by declaring
one estimand used identically on both sides; it is not the quantile of a pooled
multi-run distribution.

Predicted queue estimands per run come from the T9 `QueuePrediction` for that
run (Q1-serial, Q1-state, Q0 mean only). They are held fixed under measured-side
block resampling (they are scenario-level predictions); run-level resampling
applies to both sides jointly. Per-request predictions (online service mean,
predictive quantiles, CRPS) are paired at record level.

### 3.3 Errors and intervals

- Relative error `e = (pred − obs) / obs` computed **inside each repetition**
  (ratio of the resampled cell estimands), never as a ratio of interval ends.
- Absolute error for deadline probabilities `e = pred − obs`.
- Interval: two-sided percentile interval at level `1 − α = 0.95` from the usable
  repetitions, Hyndman–Fan type 7 quantiles (decision D3).
- `n_usable / B < 0.95` → flag `LOW_USABLE_RESAMPLES` → INCONCLUSIVE.
- Zero-width interval (all usable repetitions equal) → `DEGENERATE_UNCERTAINTY`
  → INCONCLUSIVE (decision D6), never a fabricated-precision PASS.
- `k < min_clusters_for_decision` (default 3) → `INSUFFICIENT_CLUSTERS` →
  INCONCLUSIVE; `k = 3` (the design) → flag `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`
  on every interval (decision D4).

### 3.4 Simulation (Monte Carlo) uncertainty (decision D5)

Kept separate from measurement uncertainty and reported per run. A metric whose
cell MC standard error (`sqrt(Σ se_r²)/k`, T9 round 3) exceeds `0.1 ×` the
relevant tolerance (e.g. `0.1 × 0.10 × |obs|` for mean) is flagged
`MC_ERROR_NOT_NEGLIGIBLE` → INCONCLUSIVE. Quantile MC spread is per run only
(T9); no aggregate MC spread is invented.

## 4. Frozen `UncertaintyPolicy` (inside `evaluation_policy`)

Canonical payload (schema `paper1-uncertainty-policy-v1`), bound into
`manifest_sha256` and validated by `_validate_freeze_context` before any FINAL
access; tampering after freeze → `ManifestIntegrityError`/`UnreadableFinal`.

| Key | Default | Source |
| --- | --- | --- |
| `bootstrap_repetitions` | 2000 | runbook evaluation freeze proposal |
| `base_seed` | 20261013 | runbook |
| `primary_block_size` | 100 | runbook |
| `sensitivity_block_sizes` | `[50, 200]` | runbook |
| `interval_level` | 0.95 | D3 |
| `quantile_method` | `"hyndman_fan_7"` | D3 |
| `min_clusters_for_decision` | 3 | D4 |
| `min_usable_fraction` | 0.95 | D6 |
| `thresholds` | mean 0.10, p95 0.15, p99 0.20 (relative); deadline 0.05 (absolute) | research design §16 (unchanged) |
| `near_zero` | reference < 0.001 s → absolute tolerance mean/p95 0.001 s, p99 0.002 s | D1 (runbook proposal, needs approval) |
| `tail` | tail cells from frozen campaign (E3 ρ 0.75/0.92, E4), ≥ 10 000 completions per run, p99 relative half-width ≤ 0.20 | runbook; D7 |
| `ordinary_min_completions` | 2000 per run | runbook |
| `censoring` | quantiles: unresolved = +∞; mean: censored share ≤ 0.01 | D8 |
| `deadline_censoring` | evaluate lower and upper bounds | D8 |
| `coverage` | central 80 % and 90 %, tolerance 0.05 | runbook |
| `mc_error_fraction` | 0.10 | D5 |
| `block_sensitivity_rule` | `"DOWNGRADE_PASS_IF_ANY_SENSITIVITY_DIFFERS"` | D6 |
| `residual_rule` | ≥ 2 replicates same-sign bias > 10 % in adjacent strata with n ≥ 100 → flag | runbook; D9 |
| `model_b` | primary `PAIRED_RELATIVE_CRPS_REDUCTION`, point ≥ 0.10 and interval lower > 0, min selection clusters 3 | research design §16; D10 |

Strict validation: exact key set, types (no `bool` for numbers), finite values,
`0 < level < 1`, positive integers, sorted unique sensitivity sizes not equal to
the primary, thresholds equal to the §16 values (changing them requires an
amendment, so the validator rejects other values).

Compatibility: a T9 manifest (no `uncertainty_policy`) evaluates exactly as in T9
(report v2, `PENDING_T10`). Only a manifest with a valid `uncertainty_policy`
yields report v3.

## 5. Decision rules

### 5.1 Metric label from an interval

For a symmetric tolerance `τ` on error `e` with interval `[L, U]`:

| Condition | Label |
| --- | --- |
| `−τ ≤ L` and `U ≤ τ` | `PASS` |
| `U < −τ` or `L > τ` | `FAIL` |
| otherwise | `INCONCLUSIVE` (`STRADDLES_THRESHOLD`) |

Boundaries are inclusive for PASS. Per D4 (`k == 3` is a non-blocking caution
flag `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`; only `k < 3` emits blocking
`INSUFFICIENT_CLUSTER_REPLICATES`) and §8.1 (`D6-A1` for `DEGENERATE_UNCERTAINTY`),
any blocking flag listed in §3.3–3.4 forces `INCONCLUSIVE` (with the reason),
while `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED` is retained in `reasons` without
blocking `PASS` or `FAIL`.

Examples (τ = 0.10): `[−0.08, 0.09]` → PASS; `[−0.05, 0.12]` → INCONCLUSIVE;
`[0.11, 0.30]` → FAIL.

### 5.2 Near-zero references (D1)

Classify per metric once, from the full-sample observed cell estimand: if
`|obs| < 0.001 s`, evaluate the absolute error `pred − obs` (seconds) against
`±0.001 s` (mean, p95) or `±0.002 s` (p99) instead of the relative tolerance.
The classification is not re-decided inside repetitions (avoids label switching).
Reported with `near_zero_reference=true` and the tolerance used.

### 5.3 Tail counts and p99 precision (D7)

- p99 is evaluated only in frozen tail cells. Elsewhere: `NOT_TAIL_CELL`
  (reported descriptively, no label).
- Each run of a tail cell needs ≥ 10 000 completions; otherwise the cell's p99
  metrics are `INCONCLUSIVE` with `INSUFFICIENT_COMPLETIONS` (runbook). Counts are
  never summed across cells or runs to reach 10 000.
- Precision: observed cell p99 interval relative half-width
  `(U − L) / (2 · obs)` must be ≤ 0.20; otherwise `INCONCLUSIVE`
  (`INSUFFICIENT_TAIL_PRECISION`) even if the error interval is inside ±0.20.
- Ordinary cells: runs with < 2000 completions make every metric of that cell
  `INCONCLUSIVE` (`INSUFFICIENT_COMPLETIONS`); runs are never silently dropped.

### 5.4 Censoring (D8)

- Unresolved attempts (timeout/failure, no completion) are placed at `+∞` for
  quantiles. If the unresolved share of a run is ≥ `1 − q`, the run's `q`-quantile
  is not identified → `CENSORED_TAIL` → INCONCLUSIVE.
- Means are over completions; if any run's censored share > 0.01 → mean metric
  `INCONCLUSIVE` (`CENSORED_MEAN`).
- Deadline probability per run: lower bound counts unresolved as misses, upper
  bound as met (T9 semantics). The metric is PASS only if both bound-errors PASS,
  FAIL only if both FAIL, otherwise INCONCLUSIVE.

### 5.5 Coverage of the online service predictive distribution

Per request: indicator that observed `service_s` lies in the central `[q_{α/2},
q_{1−α/2}]` interval of the online mixture (80 % and 90 %). Per-run coverage,
equal-run cell coverage; error `coverage − nominal` vs `±0.05` with the §5.1 rule.
Online mixture quantiles generalize the T9 `_online_mixture_median` (bracketed
bisection over the length PMF mixture CDF, no 60 s cap).

### 5.6 Cell and queue-model labels

Adequacy is reported per `(cell, queue_model)` for the "service kernel plus its
named queue abstraction" (research design §16):

- Q1-serial and Q1-state (when supported): mean W/T, p95 W/T, p99 W/T (tail cells),
  deadline probabilities over the frozen grid, service coverage 80/90 %.
- Q0: mean W/T only; quantile/deadline metrics `NOT_APPLICABLE`.
- Unsupported queue outputs (`UNSUPPORTED_S0`, `UNSUPPORTED_STATE_CONTRACT`,
  `NOT_APPLICABLE_*`) carry that status; never a label.

`combine_metric_labels`: any `FAIL` → `NOT_ADEQUATE`; else all applicable `PASS`
and no residual flag (D9) → `ADEQUATE_IN_DECLARED_REGION`; else `INCONCLUSIVE`.
Labels never cross cells/regimes; cross-regime summaries are lists.

### 5.7 Block-size sensitivity (D6)

Run the full decision with `b = 50` and `b = 200`. If any sensitivity label
differs from the primary, a primary `PASS` is downgraded to `INCONCLUSIVE`
(`BLOCK_SIZE_SENSITIVE`); `FAIL`/`INCONCLUSIVE` are unchanged. All three intervals
are reported.

### 5.8 Model B escalation gate (D10)

Inputs: SELECTION per-request CRPS of the frozen Model A and the candidate B,
with `run_id` and record order (blocks). Flat vectors without run identity raise.

- Estimand: paired relative reduction `R = 1 − (Σ_r w_r mean_r(CRPS_B)) /
  (Σ_r w_r mean_r(CRPS_A))`, equal run weights (ratio of means, not mean of
  per-request ratios; no `1e-9` floor).
- Interval: paired hierarchical bootstrap over selection runs/blocks (§3.1).
- `ESCALATION_SUPPORTED` iff point `R ≥ 0.10` and interval lower bound `> 0`;
  `NOT_SUPPORTED` if point `< 0.10` or upper bound `≤ 0`; otherwise
  `INCONCLUSIVE`. Fewer than 3 selection runs → `INCONCLUSIVE`
  (`INSUFFICIENT_CLUSTERS`).
- A baseline mean CRPS whose interval includes values `≤ 0` cannot support a
  relative claim → `INCONCLUSIVE`.
- Output reports `n_clusters`, `n_usable`, the interval and flags; it never
  activates E6 or fits Model B.

## 6. References and oracle values

Sources (accessed 2026-10-26):

- **A:** Efron & Tibshirani, *An Introduction to the Bootstrap* (1993), percentile
  intervals; Davison & Hinkley, *Bootstrap Methods and their Application* (1997),
  §3.8 hierarchical (two-stage) resampling.
- **B:** Field & Welsh, "Bootstrapping clustered data", *JRSS-B* 69(3), 2007,
  doi:10.1111/j.1467-9868.2007.00593.x — resampling clusters first.
- **C:** Künsch, "The jackknife and the bootstrap for general stationary
  observations", *Ann. Statist.* 17(3), 1989, doi:10.1214/aos/1176347265 — block
  resampling under dependence.
- **D:** Hyndman & Fan, "Sample quantiles in statistical packages", *Amer.
  Statist.* 50(4), 1996, doi:10.1080/00031305.1996.10473566 — type 7.
- **E:** Research design §16 and runbook evaluation-freeze proposal for thresholds,
  B, seed, blocks, coverage and near-zero proposal.

Independent synthetic oracle values (checked during planning):

| Case | Reference | Reason |
| --- | --- | --- |
| 3 runs × 1000 records, constant totals 1/1/10, cell mean, whole-run bootstrap | exact distribution {1: 8/27, 4: 12/27, 7: 6/27, 10: 1/27}; 95 % percentile interval `[1, 10]` | enumeration of 27 ordered run draws; master T10 RED |
| Same data, legacy pooled 100-blocks (30 blocks) | approx. `[2.5, 5.5]` | `1 + 9·X/30`, `X ~ Bin(30, 1/3)`; shows R16 narrowing |
| Equivalence examples, τ = 0.10 | `[−0.08, 0.09]` PASS; `[−0.05, 0.12]` INCONCLUSIVE; `[0.11, 0.30]` FAIL | §5.1 |
| Model B: A = (1e−6, 1, 1, 1), B = (0, 0.999, 0.999, 0.999) | legacy: mean of ratios 0.25075, min 0.001 → escalate **True**; ratio of means 0.0010 → not supported | R20 counterexample |
| p99 precision | obs p99 = 10, interval `[7.5, 12.5]` → half-width 0.25 → INCONCLUSIVE | §5.3 |
| Tail counts | 3 runs × 6000 completions in a tail cell → INSUFFICIENT_COMPLETIONS (not 18 000 pooled) | §5.3 |
| Censoring | run with 1.2 % unresolved → p99 `CENSORED_TAIL`; 0.5 % → p99 identified, mean OK | §5.4 |
| Near-zero | obs mean W 0.0005 s, pred 0.0012 s → absolute error 0.0007 ≤ 0.001 → evaluated by absolute rule | §5.2 |

Monte Carlo checks of the bootstrap itself use fixed seeds; tolerances are
declared in the test before running (e.g. bootstrap quantiles vs the exact
27-point distribution: each reported percentile equals the exact discrete quantile
for B = 2000, because the 2.5 %/97.5 % points fall strictly inside atoms of
probability 8/27 and 1/27).

## 7. Work packages and acceptance gates

### T10.0 — Baseline, prerequisites and counterexamples

**Files:** `.superpowers/sdd/2026-10-27-t10-hierarchical-uncertainty/`,
`results/reports/nvidia-remediation-v1/t10-baseline.md`, `tests/analysis/t10_fixtures.py`.

- [ ] Confirm T9 external acceptance (record the acceptance reference). If absent: stop.
- [ ] Read this plan, master T10, research design §§13–16, runbook evaluation
  freeze lines, T9 implementation report/limitations. Record `git status`/HEAD.
- [ ] Snapshot every file to be edited (including untracked) + SHA-256 JSON; record
  hashes of read-only files (incl. `queue_models.py`) and 8 checkpoints.
- [ ] Run `tests/analysis` and record actual counts (expected 89 after T9 R3; record
  what is observed, do not copy this number).
- [ ] Reproduce on synthetic inputs and save actual outputs: T10-D1 pooled interval
  vs whole-run oracle; T10-D5 legacy gate escalates on the §6 counterexample;
  T10-D4 a 3×6000 tail cell has no insufficiency status.
- [ ] Inspect the FINAL record schema produced by T5/T7 for a sibling-burst/group
  key and for unresolved-attempt fields; record findings (no invented fields).
- [ ] Add the "Execution plan" link to master T10 (doc-only).
- [ ] Note that `test_*` calling `check_model_b_escalation_gate(selection_crps_a=…,
  selection_crps_b=…)` (`test_evaluation.py:155-165`) encodes the defective flat-vector
  gate; it will be replaced, not weakened, in T10.5, with the reason recorded.

**Gate:** immutable baseline; no source edit; no real FINAL read.

### T10.1 — Run/block structure and paired hierarchical resampling

**Files:** `uncertainty.py`, `test_uncertainty.py`, `t10_fixtures.py`.

- [ ] RED: `hierarchical_indices` on 3 runs: each repetition has exactly `k` run
  draws; within a draw, block positions are within range and count `m_r`; same
  seed → identical; reordered input runs → identical; duplicate record index,
  empty run, blank/missing run_id, mixed `cell_key` → `ValueError`.
- [ ] RED: blocks are consecutive and disjoint; partial last block keeps its size;
  a group key spanning a block boundary extends the block; non-contiguous group raises.
- [ ] RED: pairing — a counting wrapper shows measured and predicted statistic
  callables receive identical index tuples on every repetition.
- [ ] RED: master fixture 3×1000 constant 1/1/10 → cell-mean interval `[1, 10]`;
  bootstrap distribution frequencies within 5 SE of the exact 27-point distribution.
- [ ] RED: `n_usable` counts `None` returns; `LOW_USABLE_RESAMPLES`,
  `DEGENERATE_UNCERTAINTY`, `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED`,
  `INSUFFICIENT_CLUSTERS` flags appear exactly under §3.3 conditions; nonfinite
  statistic values raise (not silently dropped).
- [ ] Implement §2.1 structures, `derive_bootstrap_seed`, `paired_bootstrap`,
  type-7 percentile helper. Memory: store block positions, expand lazily.
- [ ] GREEN.

```python
def test_t10_whole_run_interval_not_pooled_blocks():
    runs, values = t10_fixtures.constant_runs((1.0, 1.0, 10.0), n=1000)
    out = paired_bootstrap(runs, {"mean": t10_fixtures.equal_run_mean(values)},
                           policy=UncertaintyPolicy(), seed=20261013)
    assert (out["mean"].lower, out["mean"].upper) == (1.0, 10.0)
```

Run: `.venv/bin/pytest -q tests/analysis/test_uncertainty.py -k 'resampl or block or pair or interval'`.

### T10.2 — Decision rules

**Requires:** D1, D3, D4, D6, D7, D8. **Files:** `uncertainty.py`, `test_uncertainty.py`.

- [ ] RED: §5.1 table incl. inclusive boundaries (`U == τ` is PASS); flags force
  INCONCLUSIVE except the FAIL + few-clusters case.
- [ ] RED: near-zero classification uses the full-sample observed value once;
  absolute tolerances 1 ms/1 ms/2 ms; exact zero error with nonzero spread → PASS;
  zero-width interval → INCONCLUSIVE.
- [ ] RED: tail rules — 9 999 completions in one run → INSUFFICIENT_COMPLETIONS;
  3×6000 not pooled; half-width 0.25 → INSUFFICIENT_TAIL_PRECISION; non-tail cell →
  `NOT_TAIL_CELL`.
- [ ] RED: censoring — unresolved share ≥ 1 % blocks p99, 0.5 % does not; mean with
  > 1 % censored → CENSORED_MEAN; deadline both-bounds rule.
- [ ] RED: `combine_metric_labels` truth table; block-sensitivity downgrade only
  affects PASS.
- [ ] Implement; GREEN.

Run: `.venv/bin/pytest -q tests/analysis/test_uncertainty.py`.

### T10.3 — Freeze the uncertainty policy

**Requires:** all decisions used by the policy. **Files:** `uncertainty.py`,
`service_model.py` (policy builder + validation only), `test_service_models.py`,
`test_evaluation.py`.

- [ ] RED: `UncertaintyPolicy.from_payload` rejects missing/extra keys, `bool`
  numbers, NaN/Inf, level ∉ (0, 1), unsorted/duplicate sensitivity sizes, thresholds
  differing from §16, near-zero tolerances ≤ 0.
- [ ] RED: changing any policy field after freeze (B, seed, block size, level,
  tolerance, tail-cell list) with the original anchor → `ManifestIntegrityError`;
  `evaluate_final` raises before iterating `UnreadableFinal`.
- [ ] RED: T9 manifest without `uncertainty_policy` → report v2 identical to T9
  output (byte-identical JSON for the T9 fixture).
- [ ] Implement `build_t10_evaluation_policy` and validation; no other
  `service_model.py` change (diff must show only these).
- [ ] GREEN; all T8/T9 freeze tests unchanged.

Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py tests/analysis/test_evaluation.py -k 'freeze or policy or t9'`.

### T10.4 — Evaluator integration and report v3

**Requires:** D2, D5, D9. **Files:** `evaluate.py`, `test_evaluation.py`, fixtures.

- [ ] RED: synthetic two-regime FINAL (3 runs each at ρ 0.40 and 0.85, one tail
  cell with 10 000 completions/run, E4, E1): report v3 has per-cell intervals and
  labels for Q1-serial; Q0 mean-only; Q1-state `UNSUPPORTED_STATE_CONTRACT`; E1 queue
  `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL` with service metrics labeled.
- [ ] RED: constructed cells reproduce each label: inside tolerance → PASS; biased
  +20 % → FAIL; wide between-run spread → INCONCLUSIVE.
- [ ] RED: no pooled bootstrap in v3 (`legacy_pooled_*` and alias
  `bootstrap_ci["mean_total_s"]` absent); every interval carries `n_clusters`,
  `n_usable`, `level`, block size and flags.
- [ ] RED: leakage invariance from T9 still holds (mutating FINAL C/Q/W/T/N leaves
  queue predictions identical); measured-side changes alter observed estimands and
  intervals only.
- [ ] RED: coverage metric equals an independent oracle on a lognormal fixture with
  known quantiles; MC-error flag triggers when `mc_se` is inflated.
- [ ] RED: residual rule (D9 scope) flags a fixture with two replicates biased
  +12 % in adjacent ρ cells and blocks `ADEQUATE_IN_DECLARED_REGION`.
- [ ] Implement per-run/cell estimands, statistic callables, report v3
  (`paper1-final-evaluation-report-v3`), `validation_scope.uncertainty_validation_status
  = "HIERARCHICAL_BOOTSTRAP_T10"`, `scientific_acceptance=false`, renderer
  `tables/adequacy_cells.json|md` (labels with interval and flags, no bare pass word
  without its interval); v1/v2 rendering unchanged.
- [ ] GREEN: full `tests/analysis`.

### T10.5 — Model B escalation gate

**Requires:** D10. **Files:** `uncertainty.py`, `evaluate.py`, `test_evaluation.py`,
`test_uncertainty.py`.

- [ ] RED: §6 counterexample — legacy escalates, new gate `NOT_SUPPORTED`.
- [ ] RED: flat lists without run ids raise; 2 selection runs → INCONCLUSIVE
  (`INSUFFICIENT_CLUSTERS`); a strong consistent 20 % reduction over 4 runs →
  `ESCALATION_SUPPORTED` with lower bound > 0; output has no `ci_lower_bound` equal
  to the minimum per-request gain.
- [ ] Replace `check_model_b_escalation_gate` signature and the flat-vector test;
  record the replaced assertions and why they encoded R20 in
  `t10-implementation-report.md`.
- [ ] GREEN.

### T10.6 — Statistical validation, release inventory, review and handoff

**Files:** T10 reports, `nvidia_release.py`, `release.json`, master plan status.

- [ ] `t10-statistical-validation.md` + reproducible script/JSON (stdlib only,
  fixed seeds, interpreter version):
  - exact-enumeration oracle vs bootstrap for the 3-run fixture;
  - legacy pooled vs hierarchical interval width on the same data;
  - **coverage study (reported, not a pass threshold):** random-effects runs
    (between-run SD σ_b, AR(1) within-run noise ρ = 0.5) for `k ∈ {3, 10, 30}`,
    ≥ 500 simulated cells each: empirical coverage of the 95 % hierarchical
    interval for the cell mean. Under-coverage at `k = 3` is expected and must be
    reported with its measured value as a limitation;
  - block-size sensitivity under AR(1): IID (b = 1) vs b ∈ {50, 100, 200} widths;
  - runtime of one tail cell (3 × 10 000) with B = 2000 for p95/p99.
- [ ] Add `analysis/main/uncertainty.py` to `REQUIRED_RELEASE_SOURCE_FILES`;
  regenerate `release.json`; release/integration/operator tests pass.
- [ ] Verify unchanged hashes: read-only modules, T7/T8 accepted files, 8 checkpoints;
  no real FINAL access.
- [ ] One independent statistical reviewer: resampling hierarchy and pairing,
  estimands, decision rules, freeze binding, Model B gate; exact file/line evidence;
  rounds 2–3 delta-only.
- [ ] Save under `results/reports/nvidia-remediation-v1/`: `t10-baseline.md`,
  `t10-implementation-report.md`, `t10-statistical-validation.md`,
  `t10-independent-review.md`, `t10-test-results.json`, `t10-limitations.md`.
- [ ] SDD folder: baseline files/hashes, final hashes, full untracked-inclusive patch,
  fix-only patches per round, RED and GREEN logs **actually written to disk** for
  each work package; replay every patch with zero `patch` warnings.
- [ ] Whitespace/EOF scan of all T10 files (they are untracked; `git diff --check`
  does not cover them).
- [ ] Tick master T10 boxes only for demonstrated results; `graphify update .`.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis/test_uncertainty.py tests/analysis/test_evaluation.py tests/analysis/test_length_model.py tests/analysis/test_service_models.py tests/analysis/test_queue_models.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_operator_workflow.py
.venv/bin/ruff check --no-cache analysis/main/uncertainty.py analysis/main/evaluate.py analysis/main/service_model.py tests/analysis/test_uncertainty.py tests/analysis/t10_fixtures.py tests/analysis/test_evaluation.py tests/analysis/test_service_models.py src/paper1/nvidia_release.py
PYTHONDONTWRITEBYTECODE=1 bash environment/nvidia/build-release.sh --verify-context-only
git diff --check
graphify update .
```

## 8. Decisions requiring approval

| ID | Question | Recommended default | Alternative and consequence |
| --- | --- | --- | --- |
| D1 | Near-zero convention | Observed reference < 1 ms → absolute tolerance 1 ms (mean, p95), 2 ms (p99); classified once from the full sample | Different cutoff/tolerances (must be fixed before FINAL); or no near-zero rule (relative errors explode for waits near 0) |
| D2 | Cell estimand (resolves T9 R3 open item) | Equal-run mean of per-run estimands for all metrics, identical for predicted and observed; quantile fields named `equal_run_mean_pXX` | Equal-run mixture quantile of pooled distributions: closer to "cell latency distribution" but needs per-run predicted distributions from `queue_models.py` (read-only in T10) → scope increase |
| D3 | Interval method and level | Two-sided 95 % percentile, type 7 | 90 % (TOST-style, less conservative); BCa (needs jackknife over runs, unstable with k = 3) |
| D4 | Few clusters (k = 3 by design) | Allow PASS with mandatory flag `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED` and report the T10.6 coverage study; k < 3 → INCONCLUSIVE | Forbid PASS when k < 5: every main-campaign adequacy claim becomes INCONCLUSIVE; or add a run-level t-interval sensitivity row |
| D5 | Simulation uncertainty | Separate; MC SE > 10 % of tolerance → INCONCLUSIVE | Propagate by resampling MC replications inside the bootstrap (costlier, mixes sources) |
| D6 | Degenerate intervals, usable fraction, block sensitivity | Zero-width → INCONCLUSIVE; usable < 95 % → INCONCLUSIVE; PASS downgraded if b = 50/200 changes the label | Report-only sensitivity (more PASS, less robust) |
| D7 | Tail cells and precision | Frozen tail cells (E3 ρ 0.75/0.92, E4), ≥ 10 000 completions per run, p99 relative half-width ≤ 20 % | Evaluate p99 in ordinary cells too (not supported by sample design; runbook forbids p99 claims there) |
| D8 | Censoring | Quantiles: unresolved = +∞, not identified if share ≥ 1 − q; means: censored share ≤ 1 %; deadline: both-bounds rule | Treat unresolved as completed at timeout (biases tails low; not recommended) |
| D9 | Residual-pattern rule scope | Implement runbook rule on the ρ axis of queue cells and the `C_adm` axis of service residuals; flag blocks ADEQUATE; other axes (Lin/N/task/time) as T11 diagnostics | All axes now (larger scope); or report-only flag |
| D10 | Model B rule | Ratio-of-means paired CRPS reduction; point ≥ 10 % and lower bound > 0; ≥ 3 selection runs | Require lower bound ≥ 10 % (stricter, often INCONCLUSIVE with few runs) |

### 8.1 Round-4 / Round-5 amendments (approved by user 2026-10-27)

- **D6-A2 (degenerate intervals — supersedes D6-A1(b)):** zero-width interval (`L == U`, finite):
  - **(a)** if wholly outside tolerance (`U < −τ` or `L > τ`) and no non-degenerate blocking flag is present → `FAIL`, keep flag `DEGENERATE_UNCERTAINTY`;
  - **(b)** all other zero-width cases (`−τ ≤ L == U ≤ τ`, **including** boundary probabilities `0` or `1` across clustered/dependent runs) → `INCONCLUSIVE` (`DEGENERATE_UNCERTAINTY`), never `PASS`. Because requests within a queueing/admission run are dependent, a request-level binomial bound (`1 − 0.05**(1 / min_r n_r)`) is statistically invalid under cluster dependence (e.g., if each run has a 10 % probability of a cluster-wide failure state, `0.9**3 = 72.9 %` of 3-run campaigns observe zero misses in all 3 runs despite a 10 % > 5 % true miss rate);
- **D11 (source binding):** `analysis/main/uncertainty.py` is added to `REQUIRED_ANALYSIS_SOURCE_FILES` so the decision code is bound into manifest source digests.
- **D9 clarification:** ρ-axis residuals are per queue model (`Q1-serial`; `Q1-state` when supported; `Q0` mean only), using per-run relative bias of the mean total time and mean wait (each metric checked separately) for that queue model; `C_adm` axis stays on service residuals.
- **D4 governs §5.1:** `FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED` is non-blocking (D4); the §5.1 sentence is superseded where it conflicts.
- **Policy pinning (P1-4):** every decision-relevant field in `UncertaintyPolicy` must equal the §4 table value exactly; `bootstrap_repetitions` must be `≥ 2000` (more only increases precision); `base_seed == 20261013`. Any other value → `ValueError` (requires a versioned amendment).

## 9. Completion and stop checklist

- [ ] No interval is computed from pooled requests or pooled blocks across runs.
- [ ] Measured and predicted quantities share the same resampled indices.
- [ ] Every interval reports clusters, usable repetitions, level, block size, flags.
- [ ] Threshold-straddling, degenerate, few-usable, insufficient-count, censored or
  imprecise cases are INCONCLUSIVE, never PASS.
- [ ] p99 only in tail cells with ≥ 10 000 completions per run and ≤ 20 % precision.
- [ ] Near-zero convention, thresholds and all parameters are frozen in the manifest
  and checked before FINAL access.
- [ ] Model B gate uses paired cluster resampling on SELECTION; no `min(gain)` CI.
- [ ] MC error reported separately; no aggregate MC spread invented.
- [ ] T9 manifests still produce v2 `PENDING_T10`; v3 only with a frozen policy.
- [ ] `scientific_acceptance=false`; G5 not claimed.
- [ ] Read-only hashes, checkpoints, release regeneration, replayable diffs with zero
  warnings, saved RED/GREEN logs, statistical validation and independent review complete.

Stop for a required new dependency, an unapproved decision needed by the current
step, a threshold/scientific amendment, an unexpected conflict with user changes,
missing T9 acceptance, or a third unresolved review round. Report the minimal
counterexample and bounded options.

## 10. Prompt to give Antigravity

```text
Implement the complete T10 plan at:
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/docs/plans/2026-10-26-t10-hierarchical-uncertainty-adequacy-implementation-plan.md

Use the existing paper1-wp0-wp1 worktree. First confirm T9 is externally accepted;
otherwise stop. Read the plan, master T10, research design §§13–16, the runbook
evaluation-freeze lines and the T9 reports. Use the approved D1–D10 decisions in §8
(stop if a needed decision is not approved). Complete T10.0–T10.6 sequentially with
RED/GREEN evidence saved to disk and an independent statistical review.
Synthetic data only: do not open real FINAL or tune anything on it.
Keep probability_scores.py, length_model.py and queue_models.py byte-identical;
service_model.py may only gain the uncertainty-policy builder and validation.
Do not change thresholds, families, fitting, CRPS, S0, queue simulators or MC policy.
Resample whole runs then consecutive within-run blocks, paired for measured and
predicted; no pooled-block interval. Straddling/degenerate/insufficient/censored/
imprecise cases are INCONCLUSIVE. Freeze the uncertainty policy into the manifest and
check it before FINAL access. Replace the flat-vector Model B gate with paired cluster
resampling on SELECTION. Keep scientific_acceptance=false. No stage/commit/push,
dependency install, Docker/GPU/download or provider action. Save baseline, statistical
validation, full and fix-only diffs (zero patch warnings), independent review, test
results and limitations at the specified paths. Maximum three review/fix rounds;
later rounds examine only their delta. Hand all artifact paths back for Codex review.
```
