# T9 Service Moments, Isolated S0 and Separated Queue Baselines — Implementation Plan

> **For agentic workers:** Use `superpowers:subagent-driven-development` or
> `superpowers:executing-plans` when available. Execute T9.0–T9.6 sequentially,
> using RED → minimal change → GREEN. A separate reviewer checks the final
> probability/queueing and leakage changes. If skills are unavailable, follow this
> explicit process without installing plugins. No stage/commit/push.

**Goal:** Replace median-as-mean and deterministic service substitution with the
models' actual moments and stochastic draws; fit and freeze an isolated `S0`
law from eligible TRAIN evidence; compute Q0, Q1-serial, Q1-state and measured
Q2 as separately labeled outputs per run/cell/model/mode/regime, without measured
FINAL admission state ever driving an arrival-time prediction.

**Architecture:** Keep the accepted T8 fitting, CRPS scorer and freeze/receipt
machinery. Add law-level moments/sampling helpers to `service_model.py`, an
explicit `S0` fitting/support path, a frozen queue policy inside the existing
v2 `evaluation_policy`, scenario-level queue functions in `queue_models.py`, and
per-stratum orchestration in `evaluate.py`. T10 later adds hierarchical
uncertainty and adequacy decisions on top of these point estimands.

**Tech stack:** Existing Python 3.12 harness, dataclasses, stdlib `math`,
`random`, `statistics`, `fractions`, `hashlib`; pytest/Ruff; existing uv lock.
No new runtime dependency.

**Spec:** [Master remediation plan, T9](2026-10-16-paper1-nvidia-review-remediation-plan.md),
[research design §§6.3, 7.3–7.4, 11, 13–15](../specs/2026-09-16-paper1-research-design.md),
[rental runbook §§6, 16.1](../specs/2026-10-13-paper1-nvidia-rental-runbook.md),
[T8 plan](2026-10-26-t8-model-freeze-crps-implementation-plan.md),
[T8 closeout](../../results/reports/nvidia-remediation-v1/t8-closeout-2026-10-26.md).
Oracle values and references appear in §6.

**Status:** PLAN_READY_FOR_REVIEW, 2026-10-26. Not an implementation or
verification claim. The decisions in §8 marked **D1–D6** must be approved (or
amended) before T9.2 starts; T9.0–T9.1 may proceed under the recommended defaults
because they do not depend on those decisions.

## 1. Location, authority and boundaries

Use the existing project, not a new checkout:

```text
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing
```

- Preserve all unrelated changes, raw data, historical Mac results and accepted
  T1–T8 evidence. Snapshot before editing; never use reset/cleanup to restore a baseline.
- No real FINAL/sealed-final reads, fitting or scoring. Synthetic TRAIN/SELECTION/
  FINAL fixtures in temporary directories are allowed and must be labeled
  `OFFLINE_SYNTHETIC`. No real `S0` is fitted in T9; only the procedure is built.
- No GPU/server run, Docker build/push, model download, provider operation, paid
  service, network-dependent tests, Git staging/commit/push or automatic T10 start.
- Keep `G0 SAFE_BLOCKED`, G2 and G5 pending. A passing synthetic queue test
  grants no scientific acceptance.
- Do not change service families, fitting objectives, feature transforms, length
  hazard model, splits, workload/seeds/schedules, selection/tie rules, CRPS
  algorithms or the adequacy thresholds of research design §16.
- `analysis/main/probability_scores.py` and `analysis/main/length_model.py` are
  **read-only** (T8-accepted). Their SHA-256 must be unchanged at handoff.
- **T10 excluded:** no bootstrap redesign, confidence intervals, adequacy PASS/FAIL
  decision, near-zero convention approval, Model-B/E6 escalation. T9 may only
  stop emitting adequacy labels that rest on invalid predictions (§5.6).
- **Model-B/E6 excluded:** no iteration-level simulator. Q1-state is the
  request-level approximation of research design §11.3 only.
- Q1-state remains `UNSUPPORTED_STATE_CONTRACT` for real data until a WP5 state
  contract exists (decision **D5**). T9 implements and tests it on synthetic
  contracts only; it must not invent `K`, state support or admission semantics.
- Maximum three review/fix rounds across T9; after round 1 inspect only fix deltas.
  After round 3 unresolved blockers require an approach/scope decision.

## 2. Current defects, ownership and interfaces

Inspected starting behavior (`evaluate.py`, `queue_models.py`, `service_model.py`
at T8-accepted hashes):

| ID | Defect | Location | Consequence |
| --- | --- | --- | --- |
| T9-D1 | `_median_from_cdf` (bisection capped at 60 s) produces the per-request "predicted service", stored as `predicted_online_mean_service_s` and compared with the observed **mean** | `evaluate.py:57-66, 206-229, 265, 271-276` | For lognormal/gamma/Weibull adapters mean = median·exp(σ²/2): σ=0.5 → −11.8 %, σ=1 → −39.3 % systematic bias versus the mean; >60 s medians are silently capped |
| T9-D2 | `_predict_mean_service` returns `exp(eta)` (the lognormal **median**) under a "mean" name | `service_model.py:440-460` | Misleading name; downstream callers can mistake it for E[S] |
| T9-D3 | Q1-serial replays the median as a deterministic service time for every request (`lambda i, _rng: _sv[i]`) | `evaluate.py:231-241` | No service variability: an M/D/1-type caricature, waits and tails biased low |
| T9-D4 | The service law used by Q1 is evaluated at **measured FINAL** `c_adm`/`q_adm` | `evaluate.py:171-177, 215-227` | Arrival-time prediction consumes post-admission outcomes (research design §7.4 prohibition) |
| T9-D5 | No isolated `S0`; Q0 and Q1 use the concurrent admission-conditioned law | `evaluate.py` | Violates "Q0 and Q1-serial use the same isolated S0" (§11.1–11.2) |
| T9-D6 | Q0 λ estimated from completed FINAL arrival spans; `E[S]`, `E[S²]` from medians | `evaluate.py:242-245` | Censoring-biased rate, wrong moments, FINAL-derived input |
| T9-D7 | On `NoStationaryMean` Q0 falls back to the last simulated wait | `evaluate.py:246-249` | Fabricated stationary metric where none exists |
| T9-D8 | Q0 applied to every bundle, including burst E4 and closed/sequential stages | `evaluate.py:231-249` | Stationary label on non-Poisson/finite-window data |
| T9-D9 | All bundles pooled into one mean/p99/wait error; adequacy labels from pooled point errors | `evaluate.py:256-289` | Mixes regimes, cells, models and modes; labels without uncertainty |
| T9-D10 | Q1-state exists but is never called; measured Q2 is not reported as a separate reference | `queue_models.py:102-178` | Missing ladder separation |
| T9-D11 | Missing `arrival_s` silently defaults to the record index; arrival times are taken from measured FINAL records | `evaluate.py:161` | Fabricated timeline; schedule provenance unchecked |

Ownership:

| File | T9 responsibility |
| --- | --- |
| `analysis/main/service_model.py` | Law moments/quantiles/sampling, oracle/online service moments and draws, `S0` eligibility/fit/support, queue-policy validation in freeze context, rename/deprecate median helper |
| `analysis/main/queue_models.py` | `Q0Result`, scenario-level Q1-serial and Q1-state with marks and draw-once sampling, tie rules, Monte Carlo replication summary |
| `analysis/main/evaluate.py` | Scenario construction from frozen schedule, leakage boundary, per-stratum service/queue outputs, report v2, renderer compatibility |
| `analysis/main/probability_scores.py` | Read-only (T8) |
| `analysis/main/length_model.py` | Read-only (T8) |
| `tests/analysis/test_service_models.py` | Moments, sampling, S0 tests |
| `tests/analysis/test_queue_models.py` | Q0/Q1-serial/Q1-state oracle and invariance tests |
| `tests/analysis/test_evaluation.py` | Leakage, stratification, report and pre-FINAL gate tests |
| `tests/analysis/t9_fixtures.py` (new) | Synthetic scenarios, schedules, S0 TRAIN rows, independent oracles only |
| `src/paper1/nvidia_release.py` | No inventory change expected (no new production module); edit only if a new module is approved |
| `environment/nvidia/release.json` | Regenerate source hashes after T9 edits; preserve all pending live gates |
| `docs/plans/...`, `results/reports/nvidia-remediation-v1/t9-*` | Plan progress, baseline, reports |

No new serialization framework, no generic queueing library, no new production
module unless the reviewer shows `queue_models.py` cannot hold the scenario
functions cleanly; such a change requires recording the reason and updating the
release inventory.

### 2.1 Public API contract

Internal helper names may differ; public call sites/tests must be consistent.

```python
# service_model.py — law level (pure, no fitting, no IO)
distribution_moments(spec: DistributionSpec) -> tuple[float, float]      # (E[S], E[S^2])
distribution_quantile(spec: DistributionSpec, q: float) -> float         # exact or bracketed bisection
sample_distribution(spec: DistributionSpec, rng: random.Random) -> float

# service_model.py — model level
service_moments(model, x, z, N) -> tuple[float, float]                   # oracle law given actual N
online_service_moments(model, length_model, x, z, M) -> tuple[float, float]
service_median(model, x, z, N) -> float                                  # explicit median name
sample_service(model, x, z, N, rng) -> float                             # oracle law, one draw
sample_online_service(model, length_model, x, z, M, rng) -> tuple[int, float]  # draws N then S|N

# service_model.py — isolated S0
S0_ELIGIBILITY_SCHEMA = "paper1-s0-eligibility-v1"
select_s0_training_rows(train_rows, *, policy: S0Policy) -> S0Eligibility
fit_s0(eligibility: S0Eligibility, *, winning_family: str, contract) -> S0FitResult
s0_identity_payload(fit: S0FitResult) -> dict[str, object]               # FROZEN_S0 / UNSUPPORTED

# queue_models.py
q0_mg1(lambda_rps: float, es: float, es2: float, *, arrival_mode: str) -> Q0Result
simulate_serial(arrivals, service_law, seed)                             # existing signature kept
simulate_state(arrivals, kernel, K, seed, contract)                      # existing signature kept
simulate_scenario_serial(scenario: QueueScenario, s0_sampler, *, policy: QueuePolicy) -> QueuePrediction
simulate_scenario_state(scenario: QueueScenario, state_kernel, *, policy: QueuePolicy) -> QueuePrediction

# evaluate.py
evaluate_final(frozen_manifest, final_bundles, *, expected_manifest_sha256, deadlines=None)  # unchanged signature
```

`service_moments`/`online_service_moments` return model moments; they never
return a median. `service_median` is the only median API. `_predict_mean_service`
is renamed to `_predict_log_location_median` (private); keep no alias with the
old misleading name except a private shim if a test import requires it, and
delete that shim before handoff if no caller remains.

## 3. Probability contracts: moments, medians, sampling

### 3.1 Moments per law

All `DistributionSpec` kinds from T8 (parameter order unchanged):

| Kind | E[S] | E[S²] |
| --- | --- | --- |
| point(a) | a | a² |
| empirical(xᵢ, pᵢ) | Σ pᵢxᵢ (math.fsum) | Σ pᵢxᵢ² |
| lognormal(μ, σ) | exp(μ + σ²/2) | exp(2μ + 2σ²) |
| gamma(k, θ) | kθ | k(k+1)θ² |
| weibull(k, λ) | λΓ(1+1/k) | λ²Γ(1+2/k) |

Compute Γ ratios with `math.lgamma` when arguments are large; overflow,
non-finite or out-of-domain results raise `CrpsNumericalError` (reuse the T8
error type; do not invent silent caps). `E[S²] ≥ E[S]²` must hold within a
relative 1e-12 tolerance; violation raises.

For the existing adapter (T8 §4.1), every non-empirical family has
`E[S] = a·exp(σ²/2)` where `a = exp(eta)` is the median of the lognormal form
(token_linear uses σ=0.15). Second moments differ by family; do not assume a
lognormal variance for gamma/Weibull.

### 3.2 Oracle and online moments

```text
Oracle (actual N known):     E[S|x,z,N],  E[S²|x,z,N] from the single law.
Online (N unknown, cap M):   E[S|x,z] = Σ_n p_n E[S|x,z,n],  E[S²|x,z] = Σ_n p_n E[S²|x,z,n],
                             p_n = pmf(length_model, x, z, M) for NATURAL_EOS; point mass at M for FIXED_LENGTH.
Empirical family:            unconditional sample moments (the existing law ignores x, z, N).
```

Use `math.fsum`. Retain all positive PMF masses; do not prune. Online moments
must not read actual N. Variance of the online law is `E[S²]−E[S]²`, which
includes between-length variance; never report the average of component
variances as the online variance.

### 3.3 Medians and quantiles

`distribution_quantile`: closed form for point/empirical (lower quantile,
`inf{x: F(x) ≥ q}`) and lognormal (`exp(μ+σΦ⁻¹(q))` via `statistics.NormalDist`).
For gamma/Weibull/mixtures use bisection with **bracket expansion** (double the
upper bracket until `F(hi) ≥ q`, up to a declared cap of 200 doublings, else raise),
then ≥ 60 halvings or relative width ≤ 1e-12. No fixed 60 s cap. Weibull has a
closed form `λ(−ln(1−q))^{1/k}`; use it and test equality with bisection.

Reports carry `predicted_mean_service_s` and `predicted_median_service_s`
separately. Mean adequacy (T10) compares means with means only.

### 3.4 Sampling

Draw from the exact law; one `random.Random` stream per simulation replication,
seeded per §4.4. Allowed stdlib generators (CPython 3.12 parameterization):

| Kind | Draw |
| --- | --- |
| point | `a` |
| empirical | `rng.choices(support, weights=probabilities, k=1)[0]` on the normalized support |
| lognormal | `rng.lognormvariate(μ, σ)` |
| gamma | `rng.gammavariate(k, θ)` (shape, scale) |
| weibull | `rng.weibullvariate(λ, k)` (scale, shape — note argument order) |

Online draw: sample `N` from the PMF first using one `rng.random()` against the
cumulative PMF (`bisect`), then sample `S | N`. Return `(N, S)` so tests can
audit the length draw. Each request receives **exactly one** service draw in its
lifetime (draw-once; research design §11.3 step 3–4). Record
`sys.version` and `random` method names in reports because stdlib variate
algorithms are version-specific; reproducibility is guaranteed only within the
pinned interpreter.

Draws must be strictly positive and finite; otherwise raise (no clamping).

## 4. Isolated S0, scenarios and queue policy

### 4.1 S0 eligibility and fit (research design §11.1–11.2; runbook §16.1 item 5)

`S0` is the isolated single-request service law: TRAIN evidence with
`C_adm = 1`, `Q_adm = 0`, admission state qualified, completed, from sequential
(E1-type, `ArrivalMode.SEQUENTIAL`) runs. It is not the concurrent law evaluated
at C=1.

- `select_s0_training_rows` keeps rows with `split == "TRAIN"`, `completed`,
  `state_qualified is True`, `c_adm == 1`, `q_adm == 0`, `arrival_mode ==
  "SEQUENTIAL"` (or the stage list frozen in `S0Policy`), positive finite
  `service_s`. Missing state fields are **ineligible**, never imputed as 0.
  FINAL rows raise `FinalSplitLeakageError`.
- Support set: the distinct coverage keys among eligible rows, key defined by
  decision **D3** (recommended `(generation_mode, input_tokens,
  output_max_tokens)`, with `task_class` required to lie in the S0 training task
  set). Store the sorted support list in the S0 identity.
- Family rule (recommended under **D3**): refit the frozen **winning family's base
  form** (strip `_q`; `uses_q_adm=False`) on eligible rows with the frozen
  contract. Do not reselect a family by queue performance. If the base family
  fit fails or eligible rows < `S0Policy.min_rows` (recommended 200 per mode
  present), status is `UNSUPPORTED` with an explicit reason.
- Length component for natural-EOS S0 draws: reuse the frozen length model at
  `z = {c_adm: 1, q_adm: 0}`. It is TRAIN-fitted and part of the frozen manifest.
- `s0_identity_payload` produces the T8-validated `FROZEN_S0` mapping
  (`status`, `model_sha256`, `training_inventory_sha256`, `eligible_c_adm=1`,
  `eligible_q_adm=0`, `eligible_sample_count`, `s0_model`) plus new keys
  `s0_family_rule`, `support_key`, `support_marks`, `eligibility_schema`,
  `source_run_ids`. `training_inventory_sha256` hashes the canonical list of
  eligible row identities (run_id, request_id, service_s), not FINAL data.
- `_validate_freeze_context` additionally validates the new keys when present:
  sorted unique support marks, run IDs non-empty, family rule from an allow-list,
  `s0_model.family == base(winning_family)` under the recommended rule.
- A new freeze bundle is produced; never modify an existing T8 bundle.

### 4.2 QueueScenario: arrivals and marks come from frozen design inputs

```python
@dataclass(frozen=True, slots=True)
class PlannedAttempt:
    request_id: str
    planned_offset_s: float
    input_tokens: int
    output_max_tokens: int
    task_class: str
    generation_mode: str          # FIXED_LENGTH | NATURAL_EOS
    phase: str                    # MEASUREMENT (WARMUP only if D2 option B)

@dataclass(frozen=True, slots=True)
class QueueScenario:
    run_id: str
    model_id: str
    stage: str                    # OPEN-DEV/E3/E4/E5-queue/...
    cell_id: str
    generation_mode: str
    replicate_seed: int
    arrival_mode: str             # POISSON_RHO | PERIODIC_POISSON | CLOSED_LOOP | SEQUENTIAL
    rho_nominal: float | None
    design_lambda_rps: float | None   # ConcreteSchedule.actual_lambda (frozen)
    schedule_sha256: str
    attempts: tuple[PlannedAttempt, ...]
    regime_label: str             # e.g. FINITE_WINDOW_EMPTY_START
```

- Arrivals are the **frozen concrete schedule** planned offsets (decision **D1**,
  recommended), not measured FINAL `arrival_s`. The schedule and its SHA come
  from the pre-main scenario freeze; `queue_policy.final_schedule_sha256_by_run`
  (frozen with the model, before FINAL is opened) must contain each FINAL run.
  The evaluator recomputes the schedule SHA with the same canonical rule used by
  `freeze_schedules()`; mismatch or absence → `ManifestIntegrityError` before
  using that run.
- Marks come from the planned schedule/prompt assignment. For completed FINAL
  records, cross-check `(request_id, input_tokens, output_max_tokens,
  task_class, generation_mode)` with the planned attempt; mismatch is an
  integrity error, not a silent overwrite. FINAL `output_tokens`, `c_adm`,
  `q_adm`, `wait_s`, `service_s`, `total_s` are labels only for the queue path.
- Missing `arrival_s`/offset never defaults to an index; missing schedule makes
  that stratum `UNSUPPORTED_MISSING_SCHEDULE`.
- Closed-loop and sequential runs (E1/E2/H cells) get queue status
  `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL`; their service evaluation still runs.
- Equal planned offsets are ordered by the frozen tie rule
  `(planned_offset_s, request_id)`; record it in the queue policy.
- Dispatch lag: if the run is flagged generator-limited in its bundle evidence,
  the stratum keeps predictions but adds `GENERATOR_LIMITED_ARRIVALS` to its
  limitations; it is not silently dropped.

### 4.3 Warm-up/initial condition (decision D2)

Recommended option A: simulate measurement-phase attempts only from an empty
system and label every queue output `FINITE_WINDOW_EMPTY_START`. Option B:
prefix the frozen WARMUP schedule truncated at `warmup_min_completions`
planned attempts, simulate the combined sequence, and score measurement indices
only. Option B must never use the observed warm-up length (an outcome). The
chosen option is frozen in `queue_policy.initial_condition`.

### 4.4 Frozen queue policy (inside `evaluation_policy`)

T8 currently requires `queue_validation_status == "PENDING_T9"`. T9 extends the
allowed values without a manifest schema bump (the mapping is already hashed):

```text
evaluation_policy.queue_validation_status ∈ {"PENDING_T9", "QUEUE_POLICY_FROZEN_T9"}
evaluation_policy.queue_policy (required iff QUEUE_POLICY_FROZEN_T9):
  schema_version            = "paper1-queue-policy-v1"
  arrival_source            = "FROZEN_CONCRETE_SCHEDULE"          (D1)
  initial_condition         = "FINITE_WINDOW_EMPTY_START" | "FROZEN_WARMUP_PREFIX_MIN"   (D2)
  tie_rule                  = "PLANNED_OFFSET_THEN_REQUEST_ID"
  event_order               = "DEPARTURES_ARRIVALS_JOINT_ADMISSIONS"
  mc_replications           = 200                                  (D4)
  base_seed                 = 20261013
  seed_derivation           = "SHA256(base_seed|run_id|model_id|queue_model|replication)[:16]"
  final_schedule_sha256_by_run = {run_id: sha256, ...}
  q0_applicable_arrival_modes  = ["POISSON_RHO"]
  q1_state_contract         = {"status": "UNSUPPORTED"} | {"status": "FROZEN_WP5", "K": int,
                               "max_supported_c_adm": int, "max_supported_q_adm": int|null,
                               "contract_sha256": hex64, "calibration_provenance": [...]}   (D5)
  interpreter               = sys.version string captured at freeze
```

- `uncertainty_validation_status` remains `PENDING_T10`; `scientific_acceptance`
  remains `false`.
- `QUEUE_POLICY_FROZEN_T9` requires `s0_identity.status ∈ {FROZEN_S0,
  UNSUPPORTED}`; `PENDING_T9` S0 with a frozen queue policy is invalid.
- A v2 manifest still carrying `PENDING_T9` verifies as before, but every queue
  output is `UNSUPPORTED_QUEUE_POLICY_PENDING`; no Q0/Q1 number is emitted.
- Per-replication seed: integer from the first 16 hex chars of the SHA-256 of the
  canonical string above. Same seed for Q1-serial and Q1-state replications of
  the same index is **not** required; record the derivation.

## 5. Queue models and evaluator contracts

### 5.1 Q0 — M/G/1 (research design §11.1)

```python
@dataclass(frozen=True, slots=True)
class Q0Result:
    status: str          # STATIONARY_MEAN | NO_STATIONARY_MEAN | NOT_APPLICABLE_ARRIVALS | UNSUPPORTED_S0
    rho0: float | None
    mean_wait_s: float | None
    mean_total_s: float | None   # E[W0] + E[S0]
    lambda_rps: float | None
    es_s: float | None
    es2_s2: float | None
    reason: str
```

- λ = `design_lambda_rps` (frozen); `E[S0]`, `E[S0²]` = averages over the
  scenario's planned measurement marks of `online_service_moments(S0, length,
  x, z={1,0}, M)` (empirical mark mixture of the declared workload, research
  design §11.1). Not from FINAL outcomes, not from medians.
- `rho0 = λE[S0]`. If `rho0 ≥ 1` (or moments invalid): `NO_STATIONARY_MEAN`,
  `mean_wait_s = None`. Never substitute a simulated wait.
- Only `POISSON_RHO` is applicable; `PERIODIC_POISSON` (E4) →
  `NOT_APPLICABLE_ARRIVALS`; closed/sequential → `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL`.
- Q0 produces means only; no p95/p99/deadline (research design §11.1).
- Report `rho0` separately from `rho_nominal`; neither proves engine stability.
- Keep `mg1_mean` as the pure formula; `q0_mg1` wraps it with statuses.

### 5.2 Q1-serial (research design §11.2)

- One non-preemptive FCFS server, infinite queue, arrivals from §4.2,
  `S0` draws per §3.4 (natural mode: draw N at `z={1,0}` then S0|N).
- Run `mc_replications` independent replications; each replication simulates all
  planned attempts of the scenario and records waits/responses for the
  measurement indices.
- Predictive distribution = pooled measurement-index latencies across
  replications. Report mean, p50, p95, p99 for W and T, deadline probabilities
  for every frozen deadline, and Monte Carlo standard error of the mean
  (between-replication SD/√R). Quantile MC spread: report the 2.5/97.5 % range of
  per-replication quantiles as `mc_quantile_spread`; it is simulation error, not
  a real-data CI (T10).
- If any planned mark lies outside S0 support → stratum `UNSUPPORTED_S0_SUPPORT`
  listing missing marks; no extrapolated numbers.
- FCFS replay with held-out measured service durations may exist only as
  `DIAGNOSTIC_REPLAY` and never as a predictive row.

### 5.3 Q1-state (research design §11.3)

- Only when `q1_state_contract.status == "FROZEN_WP5"`; otherwise
  `UNSUPPORTED_STATE_CONTRACT` with no numbers.
- Kernel: frozen admission-online service model (the selection winner, `_q`
  allowed) at **simulated** post-decision `(C_adm, Q_adm)`; draw N from
  `pmf(length, x, z_sim, M)`, then S|N, z_sim; draw once at admission.
- Event order departures → arrivals → joint admissions; arrivals tie-broken by
  the frozen rule; joint admissions share `(C_adm, Q_adm)`.
- Simulated state outside `max_supported_c_adm`/`max_supported_q_adm` raises
  `UnsupportedStateError` → stratum `UNSUPPORTED_STATE_OUT_OF_SUPPORT` with the
  first offending state; no clamping, no partial number.
- Existing `simulate_state` is believed correct for these rules. Add regression
  tests first; modify it only if a test proves a defect (master T9 item 5), and
  record that RED evidence. Required minimal change regardless: accept an
  explicit tie order (pre-sorted arrivals with request IDs) instead of relying on
  input order alone.
- Report the same estimands as Q1-serial. Never label Q1-serial output as batching.

### 5.4 Q2 — measured reference

Measured per-stratum statistics from FINAL records: mean/p50/p95/p99 of W and T,
deadline bounds `[m/n, (m+u)/n]` over all attempts (research design §6.3),
completed/failed/unresolved counts, observed throughput. Labeled `Q2_MEASURED`;
never called a predictor and never fed into Q0/Q1.

### 5.5 Service evaluation per stratum

Allowed to use measured FINAL `c_adm/q_adm` (admission-conditioned diagnostic,
research design §7.4/§15.1): oracle and online mean CRPS (existing T8 scorer),
`predicted_mean_service_s` = mean over records of `online_service_moments(...)[0]`
at measured z, `predicted_median_service_s` separately, observed mean/median.
Label `ADMISSION_CONDITIONED_DIAGNOSTIC`. These numbers never enter Q0/Q1.

### 5.6 Strata, aggregation and report v2

- Stratum key: `(model_id, stage, cell_id, generation_mode, arrival_mode,
  rho_nominal or regime label, run_id/replicate_seed)`; one FINAL run per stratum.
- Within-cell summary across replicates: equal-run mean of per-run estimands for
  identical `(model_id, stage, cell_id, generation_mode, arrival_mode, regime)`;
  never pool across regimes, cells, models or modes. Cross-regime curves are
  lists of within-cell summaries, not a pooled number.
- `EvaluationReport` adds `strata: tuple[Mapping[str, Any], ...]` and
  `cell_summaries: tuple[...]`; schema `paper1-final-evaluation-report-v2`.
- Remove pooled predicted-vs-observed comparisons and the
  `ADEQUATE/INADEQUATE` labels for service mean and p99 tail from top-level
  `adequacy`; replace with `"PENDING_T10"` and keep point errors per stratum as
  `point_error_*` fields (relative only when the reference ≥ 1 ms; otherwise
  `absolute_error_s` with `near_zero_reference=true`; the threshold choice is
  T10/approval, T9 only avoids division by ~0).
- Top-level `metrics` keeps only attempt/completion counts and clearly prefixed
  `observed_pooled_descriptive_*` values. The legacy pooled bootstrap block is
  left numerically unchanged but renamed in output to
  `legacy_pooled_block_bootstrap_mean_total_s` with scope `LEGACY_PENDING_T10`.
- `validation_scope.queue_validation_status = "QUEUE_ESTIMANDS_T9"` when a frozen
  queue policy was used, else `UNSUPPORTED_QUEUE_POLICY_PENDING`;
  `uncertainty_validation_status = "PENDING_T10"`; `scientific_acceptance=false`.
- `rq_rows`: RQ2/RQ3/RQ4 reference stratum/cell summary IDs and carry
  `adequacy="PENDING_T10"`. `generate_reproducible_tables_and_figures` must still
  render v1 (legacy) and v2 reports; add v2 stratum table output
  `tables/queue_strata.json` and `.md`. No pass wording in rendered tables.

## 6. References and oracle values

Sources (accessed 2026-10-26):

- **A:** Kleinrock, *Queueing Systems Vol. 1* (1975), Pollaczek–Khinchine mean
  waiting time `E[W]=λE[S²]/(2(1−ρ))`, M/M/c Erlang-C delay.
- **B:** Python 3.12 `random` documentation for `lognormvariate`, `gammavariate`
  (shape, scale) and `weibullvariate(alpha=scale, beta=shape)`.
- **C:** Research design §§11.1–11.3 for applicability and event rules.
- Distribution moments are standard (lognormal, gamma, Weibull definitions).

Independent synthetic oracle values (checked during planning, units seconds):

| Case | Reference | Reason |
| --- | --- | --- |
| LN(μ=0, σ=1) | E=1.6487212707001282, E²=7.38905609893065, median=1 | exp(½), exp(2); master T9 RED |
| Gamma(k=2, θ=3) | E=6, E²=54 | kθ, k(k+1)θ² |
| Weibull(k=2, λ=1) | E=0.8862269254527578, E²=1 | Γ(1.5), Γ(2) |
| Weibull(k=0.5, λ=1) | E=2, E²=24 | Γ(3), Γ(5) |
| Empirical (1,2,6) uniform | E=3, E²=41/3 | Fraction |
| Online point mixture a=(1,3), p=(¼,¾) | E=5/2, E²=7 | total expectation |
| Adapter median vs mean, σ | mean/median = exp(σ²/2) | T9-D1 counterexample |
| M/G/1 λ=0.2, E=2, E²=8 | E[W]=4/3 | existing test |
| M/M/1 λ=0.5, μ=1 | E[W]=1 | PK with E²=2 |
| M/D/1 λ=0.5, S=1 | E[W]=0.5 | PK with E²=1 |
| M/M/2 λ=1, μ=1 | Erlang-C 1/3, E[W]=1/3 | independent oracle for Q1-state K=2 |
| ρ0 = 1 | NO_STATIONARY_MEAN | boundary |

Planning sanity runs (CPython, 400 000 arrivals, first 10 % discarded):
M/M/1 MC 1.008, M/M/2 MC 0.330. These show feasibility, not test thresholds.

Monte Carlo tests must use fixed seeds, long horizons, a discarded initial
segment (test-only, to approximate stationarity), and tolerances of the form
`|estimate − oracle| ≤ 4·SE_batch + bias_allowance`, where `SE_batch` is a
batch-means standard error (≥ 20 batches) and `bias_allowance` is declared in the
test before running (recommended 0.02 absolute for ρ=0.5 cases). Report the
observed SE and z-score. Fixed seeds make tests deterministic; they are regression
checks, not stochastic guarantees.

## 7. Work packages and acceptance gates

### T9.0 — Baseline and counterexamples

**Files:** `.superpowers/sdd/2026-10-26-t9-queue-moments-baselines/` (worktree
root `.superpowers`), `results/reports/nvidia-remediation-v1/t9-baseline.md`,
`tests/analysis/t9_fixtures.py`.

- [ ] Read this plan, master T9, research design §§7.3–7.4, 11, 15, runbook §16.1,
  T8 closeout. Record `git status`/HEAD.
- [ ] Snapshot every file to be edited (including untracked) with SHA-256 JSON;
  record SHA-256 of read-only `probability_scores.py`, `length_model.py`, T7/T8
  accepted files and 8 protected historical checkpoints.
- [ ] Run `tests/analysis` and record actual counts/warnings.
- [ ] Reproduce on synthetic inputs and save actual outputs (not prose values):
  T9-D1 median-vs-mean gap for σ ∈ {0.15, 0.5, 1.0}; T9-D3 zero service variance
  in Q1; T9-D4 changing FINAL `c_adm` changes Q1 waits; T9-D7 fallback value at
  ρ≥1; T9-D8 Q0 emitted for an E4 bundle; T9-D9 pooled labels.
- [ ] Note that `test_c7_i4_evaluate_final_runs_q0_q1_queue_models...` encodes the
  defective behavior (pooled median-based Q0/Q1 and INADEQUATE label); it will be
  replaced, not weakened, in T9.5, with the reason recorded.

**Gate:** immutable baseline; no real FINAL read; no source edit yet.

### T9.1 — Law moments, medians and sampling

**Files:** `service_model.py`, `test_service_models.py`, `t9_fixtures.py`.

- [ ] RED: LN(0,1) moments and median; gamma/Weibull/empirical/point oracles §6;
  `E[S²]≥E[S]²`; Weibull quantile closed form equals bisection; quantile beyond
  60 s (e.g. LN μ=6) is not capped.
- [ ] RED: online moments of the point mixture equal (5/2, 7); FIXED_LENGTH online
  moments equal oracle moments at N=M; changing actual N in the record does not
  change online moments.
- [ ] RED: sampling — 200 000 fixed-seed draws per law: sample mean within 5·SE
  of E[S], sample second moment within 5·SE, KS statistic below the 1 % critical
  value `1.63/√n` against `distribution_cdf`; online draw frequencies of N match
  the PMF (χ² at 1 % with declared bins); non-positive/non-finite draws raise.
- [ ] Implement §2.1 law/model APIs; rename the median helper; no change to CRPS
  functions or fitting.
- [ ] GREEN; `probability_scores.py`/`length_model.py` hashes unchanged.

```python
def test_t9_lognormal_mean_is_not_median():
    spec = DistributionSpec("lognormal", (0.0, 1.0))
    es, es2 = distribution_moments(spec)
    assert es == pytest.approx(math.exp(0.5), rel=1e-14)
    assert es2 == pytest.approx(math.exp(2.0), rel=1e-14)
    assert distribution_quantile(spec, 0.5) == pytest.approx(1.0, rel=1e-12)
```

Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py -k 't9 and (moment or sample or quantile)'`.

### T9.2 — Isolated S0 eligibility, fit, support and freeze binding

**Requires:** approved D3. **Files:** `service_model.py`, service tests, fixtures.

- [ ] RED: rows with C=2, Q=1, missing `state_qualified`, missing `c_adm`,
  non-SEQUENTIAL stage, failed completion or FINAL split are excluded/raise;
  `q_adm` missing is ineligible, not zero.
- [ ] RED: S0 fitted from eligible rows differs from the concurrent model
  evaluated at C=1 on a synthetic dataset where concurrency inflates service;
  `_q` winner yields a base-family S0 with `uses_q_adm=False`.
- [ ] RED: insufficient rows or failed fit → `UNSUPPORTED` with reason and null
  hashes; support marks recorded exactly; a mark outside support is detected.
- [ ] RED: tampering S0 model, support list, inventory hash or family rule in a
  frozen manifest is rejected by `verify_model_manifest` with the original anchor.
- [ ] Implement eligibility/fit/identity and extend `_validate_freeze_context`
  for the new S0 keys and queue policy (§4.4), including the
  `PENDING_T9`/`QUEUE_POLICY_FROZEN_T9` compatibility rules.
- [ ] GREEN; T8 freeze tests unchanged except where they assert the old
  `PENDING_T9`-only rule, which is extended, not removed.

Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py`.

### T9.3 — Queue primitives: Q0, Q1-serial, Q1-state

**Requires:** approved D4, D5. **Files:** `queue_models.py`, queue tests, fixtures.

- [ ] RED Q0: §6 PK oracles; ρ0=1 and ρ0>1 → `NO_STATIONARY_MEAN` with
  `mean_wait_s=None`; PERIODIC_POISSON → `NOT_APPLICABLE_ARRIVALS`; no simulated
  fallback.
- [ ] RED Q1-serial: deterministic Lindley trace (existing); stochastic M/M/1
  ρ=0.5 and M/D/1 means agree with PK within §6 MC tolerance; each request draws
  exactly once (counting sampler); service variance of draws > 0 for
  non-degenerate laws; same seed reproduces identical outputs.
- [ ] RED Q1-state: K=1 with state-independent kernel equals Q1-serial using
  common per-request random numbers; K=2 exp kernel matches Erlang-C E[W]=1/3
  within tolerance; joint admissions share `(C,Q)`; equal-offset arrivals follow
  `(offset, request_id)` regardless of input order; out-of-support state raises;
  unsigned contract raises; kernel receives simulated, never externally supplied,
  states.
- [ ] Implement `Q0Result`/`q0_mg1`, scenario simulation wrappers, replication
  summary (mean, quantiles, deadlines, MC SE, quantile spread). Change
  `simulate_state` internals only for a RED-proven defect or the tie-order input.
- [ ] GREEN; existing four queue tests still pass unmodified.

```python
def test_t9_q0_unstable_has_no_mean_and_no_fallback():
    got = q0_mg1(0.5, 2.0, 8.0, arrival_mode="POISSON_RHO")
    assert got.status == "NO_STATIONARY_MEAN"
    assert got.mean_wait_s is None and got.mean_total_s is None
```

Run: `.venv/bin/pytest -q tests/analysis/test_queue_models.py`.

### T9.4 — Scenario inputs and leakage boundary

**Requires:** approved D1, D2. **Files:** `evaluate.py` (scenario builder),
evaluation tests, fixtures.

- [ ] RED: schedule SHA absent from `final_schedule_sha256_by_run` or recomputed
  SHA mismatch → `ManifestIntegrityError` before any queue computation; a FINAL
  record mark disagreeing with its planned attempt → integrity error; missing
  offsets never default to indices.
- [ ] RED (master T9 item 6): replacing every FINAL `c_adm`, `q_adm`, `wait_s`,
  `total_s`, `output_tokens` with different values leaves **all** Q0/Q1-serial/
  Q1-state predictions byte-identical, while admission-conditioned service CRPS
  and predicted mean service legitimately change when `c_adm/q_adm` change.
- [ ] RED: closed-loop/sequential runs get `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL`;
  generator-limited flag adds the limitation without dropping the stratum.
- [ ] Implement `QueueScenario`/`PlannedAttempt` construction from the documented
  bundle/schedule fields; inspect the actual T5/T7 schedule row format and fail
  closed if marks are unavailable, rather than reconstructing them from outcomes.
- [ ] GREEN.

Run: `.venv/bin/pytest -q tests/analysis/test_evaluation.py -k 't9 and (scenario or leakage)'`.

### T9.5 — Evaluator integration, strata and report v2

**Files:** `evaluate.py`, evaluation tests, fixtures.

- [ ] RED: synthetic two-regime FINAL (ρ 0.40 and 0.85) plus E4 and E1 bundles —
  report has separate strata; no pooled predicted-vs-observed number across them;
  E4 has Q0 `NOT_APPLICABLE_ARRIVALS` but Q1 outputs; E1 has queue
  `NOT_APPLICABLE_CLOSED_OR_SEQUENTIAL` and service rows.
- [ ] RED: `predicted_mean_service_s` equals the average of online means
  (not medians) on a lognormal fixture with σ=1, differing from the median by
  exp(½) within 1e-12 relative.
- [ ] RED: manifest with `PENDING_T9` queue status → queue outputs
  `UNSUPPORTED_QUEUE_POLICY_PENDING`, no Q numbers; S0 `UNSUPPORTED` → Q0/Q1-serial
  `UNSUPPORTED_S0`; Q1-state without WP5 contract → `UNSUPPORTED_STATE_CONTRACT`.
- [ ] RED: no `ADEQUATE`/`INADEQUATE` strings anywhere in v2 output; top-level
  adequacy values are `PENDING_T10`; near-zero references report absolute error.
- [ ] RED: pre-FINAL guard from T8 still blocks `UnreadableFinal` for tampered
  queue policy/S0 identity (policy is part of the hash).
- [ ] Replace `test_c7_i4_evaluate_final_runs_q0_q1...` with
  `test_t9_queue_ladder_is_stratified_and_leakage_free`; record the replaced
  assertions and why they encoded defective behavior in `t9-implementation-report.md`.
- [ ] Implement per-stratum orchestration, cell summaries, report v2 and renderer
  support; keep legacy renderer behavior for v1 reports.
- [ ] GREEN: full `tests/analysis`.

Run: `.venv/bin/pytest -q tests/analysis`.

### T9.6 — Numerical validation, review and handoff

**Files:** T9 reports, master plan status, release descriptor hashes.

- [ ] Run targeted and full analysis tests; release/integration/operator tests
  after descriptor regeneration. Report actual counts and skips separately.
- [ ] `t9-numerical-validation.md` + reproducible script/JSON: every §6 oracle,
  MC estimates with SE/z-scores, sampling KS/χ² values, interpreter version.
- [ ] Verify unchanged hashes: `probability_scores.py`, `length_model.py`, T7/T8
  accepted files, 8 historical checkpoints; no real FINAL access.
- [ ] One independent reviewer covers probability moments/sampling, queue
  semantics/leakage and report scope; exact file/line evidence; rounds 2–3
  delta-only; unresolved round-3 issues stop implementation.
- [ ] Save under `results/reports/nvidia-remediation-v1/`:
  `t9-baseline.md`, `t9-implementation-report.md`, `t9-numerical-validation.md`,
  `t9-independent-review.md`, `t9-test-results.json`, `t9-limitations.md`.
- [ ] SDD folder: baseline files/hashes, final hashes, full untracked-inclusive
  patch, fix-only patches per round, command/exit transcripts; replay each patch
  against its baseline in a temporary directory and compare exact bytes.
- [ ] Update master T9 checkboxes only for demonstrated results; keep T10 pending.
  Regenerate `environment/nvidia/release.json` source hashes; `graphify update .`.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis/test_service_models.py tests/analysis/test_queue_models.py tests/analysis/test_evaluation.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_operator_workflow.py
.venv/bin/ruff check --no-cache analysis/main/service_model.py analysis/main/queue_models.py analysis/main/evaluate.py tests/analysis/test_service_models.py tests/analysis/test_queue_models.py tests/analysis/test_evaluation.py tests/analysis/t9_fixtures.py
PYTHONDONTWRITEBYTECODE=1 bash environment/nvidia/build-release.sh --verify-context-only
git diff --check
graphify update .
```

## 8. Decisions requiring approval before T9.2

| ID | Question | Recommended default | Alternative and consequence |
| --- | --- | --- | --- |
| D1 | Arrival times for Q0/Q1 | Frozen concrete schedule planned offsets, hash-bound before FINAL | Measured FINAL engine arrivals: includes dispatch lag (an outcome); allowed only as `DIAGNOSTIC_REPLAY` |
| D2 | Initial condition | Measurement attempts only, empty start, label `FINITE_WINDOW_EMPTY_START` | Frozen warm-up prefix of `warmup_min` planned attempts; closer to run conditions, more compute; never observed warm-up length |
| D3 | S0 support key and family | Key `(mode, input_tokens, output_max_tokens)`, task in S0 task set; refit winning base family on eligible SEQUENTIAL TRAIN rows; min 200 rows per mode | Interpolate across marks (needs a declared extrapolation rule and limitation); or choose S0 family separately by SELECTION CRPS (adds a selection step) |
| D4 | Monte Carlo replications/seed | R=200, base seed 20261013, SHA-256 derivation | Larger R reduces MC error at higher CPU cost; MC error never counts as real replicates |
| D5 | Q1-state for real data | `UNSUPPORTED_STATE_CONTRACT` until a WP5 contract is recorded in `docs/decisions/` | Freeze K=16 from `max_num_seqs` now: rejected by runbook §16.1 item 6 unless running-set semantics are verified |
| D6 | Adequacy labels in T9 | Remove pooled ADEQUATE/INADEQUATE; emit `PENDING_T10` and per-stratum point errors | Keep labels: would present invalid/uncertainty-free decisions; not recommended |

## 9. Completion and stop checklist

- [ ] Means are means: no median is labeled or compared as a mean anywhere.
- [ ] Moments and draws match independent oracles; draw-once per request holds.
- [ ] S0 uses only eligible isolated TRAIN evidence; unsupported marks/rows yield
  `UNSUPPORTED`, never extrapolated "calibrated" numbers.
- [ ] Q0 only for stationary Poisson with ρ0<1; no fallback; means only.
- [ ] Q1-serial is stochastic with S0; Q1-state only with a frozen contract.
- [ ] Measured FINAL C/Q/W/T/N cannot change any arrival-time prediction.
- [ ] Outputs separated by run/cell/model/mode/regime; no cross-regime pooling.
- [ ] Q2 measured reference is labeled, never a predictor.
- [ ] Queue policy and S0 identity are hash-bound and checked before FINAL access.
- [ ] No adequacy PASS/FAIL; T10 scope visible; `scientific_acceptance=false`.
- [ ] Read-only module hashes, historical checkpoints, release regeneration,
  replayable diffs, numerical report and independent review complete.

Stop for a required new dependency, an unapproved decision D1–D6 needed by the
current step, a scientific amendment, an unexpected conflict with user changes,
or a third unresolved review round. Report the minimal counterexample and bounded
options. Do not ask after each ordinary passing work package.

## 10. Prompt to give Antigravity

```text
Implement the complete T9 plan at:
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/docs/plans/2026-10-26-t9-queue-moments-baselines-implementation-plan.md

Use the existing paper1-wp0-wp1 worktree. Read the plan, master T9, research design
§§7.3–7.4, 11, 15 and the T8 closeout first. Use the approved D1–D6 decisions
recorded in §8 (stop if a needed decision is not approved). Complete T9.0–T9.6
sequentially with RED/GREEN evidence and an independent final review.
Synthetic data only: do not open real FINAL or fit a real S0.
Keep probability_scores.py and length_model.py byte-identical; do not change
families, fitting, tie rules, CRPS, thresholds, bootstrap or T1–T8 runtime.
Means must be model means, not medians; Q0/Q1-serial use the isolated S0;
Q1 draws service once per request; measured FINAL C/Q/W/T/N never drive
arrival-time predictions; outputs are stratified and Q2 is measured-only.
Q1-state stays UNSUPPORTED without a frozen WP5 contract. Emit PENDING_T10 instead
of adequacy labels. No stage/commit/push, dependency install, Docker/GPU/download
or provider action. Save baseline, numerical validation, full and fix-only diffs,
independent review, test results and limitations at the specified paths.
Maximum three review/fix rounds; later rounds examine only their delta.
Hand all artifact paths back for Codex review.
```
