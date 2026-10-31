# T8 Model Freeze Integrity and Distribution-Correct CRPS — Implementation Plan

> **For agentic workers:** Use `superpowers:subagent-driven-development` or
> `superpowers:executing-plans` when available. Execute T8.0–T8.6 sequentially,
> using RED → minimal change → GREEN. A separate reviewer checks the final
> mathematical and integrity changes. If skills are unavailable, follow this
> explicit process without installing plugins. No stage/commit/push.

**Goal:** Bind frozen prediction artifacts to independently retained evidence and
calculate CRPS for the actual oracle/online predictive distributions, without
reading real FINAL data or claiming T9/T10 scientific validity.

**Architecture:** Keep fitting and feature definitions intact. Add one small,
stdlib-only probability scoring module, version the existing model manifest,
and insert verification before evaluation accesses FINAL. Preserve old artifacts
as audit-only; do not overwrite or silently migrate them into verified evidence.

**Tech stack:** Existing Python 3.12 harness, dataclasses, JSON/SHA-256, stdlib
math/Fraction/Decimal, pytest/Ruff, existing uv lock. No new runtime dependency.

**Spec:** [Master remediation plan, T8](2026-10-16-paper1-nvidia-review-remediation-plan.md),
[research design](../specs/2026-09-16-paper1-research-design.md),
[rental runbook §§10,16](../specs/2026-10-13-paper1-nvidia-rental-runbook.md),
[T7 implementation record](../../results/reports/nvidia-remediation-v1/t7-implementation-report.md).
Mathematical references and independently checked test values appear in §5.

**Status:** PLAN_READY_FOR_IMPLEMENTATION, 2026-10-26. This is a plan, not an
implementation/verification claim. Numerical tolerances below are engineering
accuracy targets for T8, not new scientific adequacy thresholds.

## 1. Location, authority and boundaries

Use the existing project, not a new checkout:

```text
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing
```

- Preserve all unrelated changes, raw data, historical Mac results and accepted
  T1–T7 evidence. Snapshot before editing; never use reset/cleanup to restore a baseline.
- No real FINAL/sealed-final reads, fitting or scoring. Synthetic TRAIN/SELECTION/
  FINAL fixtures in temporary directories are allowed and must be labeled synthetic.
- No GPU/server run, Docker build/push, model download, provider operation, paid
  service, network-dependent tests, Git staging/commit/push or automatic T9 start.
- Keep `G0 SAFE_BLOCKED` and G2 pending. Neither manifest verification nor a
  passing synthetic CRPS test grants G5/scientific acceptance.
- Do not change families, fitting objectives, feature transforms, splits,
  workload/seeds, winner tie rules or scientific acceptance thresholds.
- **T9 excluded:** no service mean/moment correction, sampling redesign, Q0/Q1
  simulator change, S0 fitting from real data or queue leakage remediation.
- **T10 excluded:** no new bootstrap, adequacy confidence intervals, Model-B/E6
  escalation, near-zero convention approval or statistical acceptance decision.
- Hashing a model does not validate its scientific assumptions. A CRPS correction
  may change SELECTION scores/winner; report that as a versioned correction, not
  evidence that another family is scientifically best before real validation.
- Existing `token_linear` currently uses a lognormal law with fixed sigma 0.15
  and the same log-feature regression. Do not silently turn it into a deterministic
  linear service-time fit. Record the legacy name/law mismatch in limitations.
- Existing queue/uncertainty outputs remain unvalidated pending T9/T10. T8 must
  neither silently certify them nor rewrite their calculations to make tests pass.
- Maximum three review/fix rounds across T8; after round1 inspect only fix deltas.
  After round3 unresolved blockers require an approach/scope decision, not more patches.

## 2. Current defects, ownership and interfaces

Inspected starting behavior:

- `crps_from_cdf` truncates at `max(4*y_obs, 2)` by default; its domain ignores
  forecast tail mass. CDF values are silently clipped to [0,1].
- `freeze_models` produces v1 JSON/hash but omits actual service family and full
  contracts. It does not require the supplied service to equal the selection winner.
- `evaluate_final` compares two stored digest strings only when an optional expected
  digest is supplied; it does not recompute the frozen content before iteration.
- `reproduce_package_from_files` renders an evaluation report; it is not a model
  freeze loader. Do not present its existing hash-string check as model verification.

| File | T8 responsibility |
| --- | --- |
| `analysis/main/service_model.py` | Manifest v2, canonical verification, winner consistency, model→distribution adapter, selection scoring integration |
| `analysis/main/probability_scores.py` (new) | Positive-support laws, CRPS, tail bounds, numerical diagnostics; no fitting or FINAL IO |
| `analysis/main/evaluate.py` | Early integrity gate, file-based verified entrypoint, frozen-policy checks and explicit validation scope |
| `analysis/main/length_model.py` | Read-only dependency: preserve hazard fitting, PMF, cap convention and task aliases |
| `analysis/main/queue_models.py` | Read-only; T9 owns behavior changes |
| `tests/analysis/test_service_models.py` | Freeze/winner/selection regression |
| `tests/analysis/test_evaluation.py` | Pre-access integrity, policy drift and report-scope tests |
| `tests/analysis/test_probability_scores.py` (new) | Independent mathematical oracle and numerical failure tests |
| `tests/analysis/t8_fixtures.py` (new) | Synthetic data/context and independent reference calculations only |
| `src/paper1/nvidia_release.py` | Required source inventory addition only, if the new scoring module is deployed |
| `environment/nvidia/release.json` | Regenerate source hashes after T8 edits; preserve all pending live gates |
| `docs/plans/...`, `results/reports/nvidia-remediation-v1/t8-*` | Plan progress, baseline, test/mathematics/migration/limitations reports |

No new general serialization framework, plugin backend system or numerical library.
If reliable special-function/numerical evaluation requires a dependency, stop and
request approval with the concrete failed oracle; never pip-install silently.

### 2.1 Public API contract

Preserve existing model/CDF fitting entrypoints. Introduce the following APIs;
internal helper names may differ, but public call sites/tests must be consistent:

```python
# service_model.py
model_manifest_payload(manifest: ModelManifest) -> dict[str, object]
verify_model_manifest(manifest: ModelManifest, expected_sha256: str) -> None
freeze_models(models, selection_report, *, freeze_context: FreezeContext) -> ModelManifest
write_frozen_model_bundle(manifest: ModelManifest, output_dir: Path) -> dict[str, object]
load_frozen_model_bundle(manifest_path: Path, receipt_path: Path, *,
                        expected_receipt_sha256: str) -> tuple[ModelManifest, str]

# evaluate.py
evaluate_final(frozen_manifest, final_bundles, *,
               expected_manifest_sha256: str, deadlines=None) -> EvaluationReport
evaluate_final_from_files(manifest_path: Path, receipt_path: Path,
                          final_paths: Sequence[Path], *,
                          expected_receipt_sha256: str) -> EvaluationReport

# probability_scores.py: primitive distributions, independent of ServiceModel
crps_distribution(distribution: DistributionSpec, y_obs: float,
                  *, policy: CrpsPolicy) -> CrpsResult
crps_mixture(components: Sequence[DistributionSpec], probabilities: Sequence[float],
             y_obs: float, *, policy: CrpsPolicy) -> CrpsResult
```

`expected_manifest_sha256` is mandatory at evaluation. For Python callers it must
come from an independently retained freeze result, not the object being verified.
For file callers, the caller supplies an independently recorded receipt SHA; the
loader verifies those receipt bytes before trusting its manifest hash. Hashes
are integrity anchors, not signatures or protection against replacing all anchors.

Retain `crps_from_cdf` as a compatibility wrapper returning float, but fail closed
without an explicit support/tail contract. Specify these keyword additions:

```python
crps_from_cdf(cdf_fn, y_obs, *, upper_s=None, steps=400,
              support_upper_s=None, tail_first_moment_bound=None,
              breakpoints_s=(), policy=None) -> float
```

`upper_s` alone is just an integration endpoint, not proof of bounded support.
`support_upper_s` is an explicit caller assertion of support [0,B]; integrate
through max(B,y). A tail callback must supply the bound in §4.3. Keep `steps` only
as a validated positive initial-work hint; it cannot waive error/convergence checks.
Bare arbitrary CDF callbacks without either contract must raise
`UnsupportedTailContractError`. Production model callers use typed distributions,
not an unannotated lambda that guesses its own support.

## 3. Frozen model v2 and receipt contract

### 3.1 Exact content to bind

Extend the frozen dataclass with a required `freeze_context: FreezeContext`.
Store immutable tuples/deep snapshots rather than retaining caller-owned dicts.
`model_manifest_payload` must explicitly serialize all semantic content below:

| Payload member | Required contents |
| --- | --- |
| Identity | schema `paper1-frozen-model-manifest-v2`, frozen=true, actual winning family, payload/algorithm versions |
| Service | actual family, both weight vectors, dispersion, empirical samples, uses_q_adm, ordered task classes, every AnalysisContract field |
| Length | weights, means/stds, ordered task classes, convergence/iterations, every AnalysisContract field |
| Feature policy | ordered names/transforms, task-alias map, numeric clamps/floors, mode mapping, cap semantics, prediction information boundary |
| Selection | full candidate scores/failures/order, winning model identity, scoring policy/mode, per-run aggregation and existing tie policy |
| Data provenance | immutable TRAIN/SELECTION input hashes and split/run identities; no FINAL records, metrics or hash inferred by opening FINAL |
| Source identity | relative analysis source inventory/hashes, including service, length, score, queue and evaluate modules; dependency-lock hash |
| Evaluation policy | units=seconds, deadlines, current metric/config conventions and pending T9/T10 validation statuses |
| S0 identity | either supplied frozen S0 + eligible TRAIN provenance, or explicit pending/unsupported status; never alias an arbitrary loaded service model as S0 |

`FreezeContext` is a frozen dataclass with explicit mappings/tuples for
`feature_policy`, `selection_provenance`, `source_file_digests`,
`dependency_lock_sha256`, `evaluation_policy`, `s0_identity`, and `crps_policy`.
All are required; no success-looking synthetic defaults for production. Fixtures
construct synthetic versions using hashes of actual fixture bytes and record
`evidence_kind=OFFLINE_SYNTHETIC` in selection provenance.

S0 boundary: T8 does not fit S0. If not supplied, use
`{"status":"PENDING_T9","model_sha256":null,"training_inventory_sha256":null}`.
If supplied, require a complete serialized S0 model, identity hash and eligible
TRAIN metadata establishing C=1,Q=0; missing support is `UNSUPPORTED`, not calibrated.
Queue acceptance cannot become verified with pending S0. T9 later produces a new
freeze bundle, never modifies an existing one.

Serialize canonical JSON with sorted string keys, compact separators, UTF-8,
`ensure_ascii=False`, `allow_nan=False`, and one final newline. Convert tuples to
arrays, preserve feature/task ordering, reject unknown schema fields and duplicate
JSON keys. Do not round learned numbers for hashing. Exclude only the manifest's
own digest and nonsemantic storage location/timestamp; no recursive self-hash.

Validation must reject unsupported schemas/families, malformed hashes, NaN/Inf,
booleans in numeric fields, invalid dimensions, nonpositive length stds, empty
empirical support, invalid dispersion, inconsistent feature/uses_q dimensions,
or family/model disagreement. Service and length contracts are serialized separately;
their shared feature/category conventions must agree. Do not demand identical
unrelated optimizer settings merely because two contracts exist.

### 3.2 Winner, policy and code binding

- At freeze, compare the full supplied service payload with
  `selection_report.winning_model`, and both actual family labels with
  `winning_family`; family-name agreement alone is insufficient.
- Preserve the current selection key exactly:
  `(round(mean_per_run_crps, 6), _COMPLEXITY_RANK[family])`, with existing candidate
  order for remaining ties. Do not replace it with a new approximate-tie rule.
- Independently recompute payload SHA at every verification. Require equality
  with BOTH stored manifest SHA and external expected SHA.
- Verify current executable source hashes/policy version against the frozen
  source inventory before evaluation. A changed score/feature implementation
  cannot consume an old artifact as verified simply because its internal hash is valid.
- Source inventory must contain the complete fixed analysis dependency set listed
  in §3.1, use project-relative safe paths, and reject missing entries, traversal
  or symlink sources. It is not sufficient to verify only whichever entries an
  input manifest happens to supply. Do not read arbitrary paths from an untrusted
  manifest, and do not serialize callable source representations as model state.
- Deadlines default to the frozen evaluation policy. An explicit override must
  match exactly or fail before accessing FINAL. Do not let a post-freeze CLI
  argument silently change the evaluation contract.
- Receipt schema `paper1-model-freeze-receipt-v1`: manifest payload SHA, manifest
  file SHA, selection provenance SHA, source inventory SHA, units and schema IDs.
  Compute these from the actual frozen bytes, not caller-supplied verified flags.
- Publish manifest and receipt together into an absent output directory using
  owned sibling staging and existing no-replace primitives. Failure preserves old
  bytes and leaves no success-looking partial output; symlinks/overwrite refused.

### 3.3 Guard before FINAL access

`evaluate_final` calls the integrity/policy gate before `len`, iteration, indexing,
conversion, logging or hashing of `final_bundles`. A dataclass frozen flag is not
a verification result. If source/receipt/schema/policy is invalid, no FINAL access.

The file-based entrypoint validates receipt, manifest, current sources and frozen
policy before opening any `final_paths`. Accept only the documented JSON bundle
format already consumed by evaluate_final; do not add a new data ingestion framework.
Read those paths only after the guard, then delegate to the same evaluator.

Legacy v1 manifests/reports are retained as audit data; no automatic v1→v2 upgrade
using new hashes or blanket `frozen=true`. Re-freeze from genuine TRAIN/SELECTION
evidence under the new scorer when authorized; never recover provenance from FINAL.

Add explicit validation-scope metadata to newly returned evaluation reports:
manifest verified, CRPS implementation version, queue validation PENDING_T9,
uncertainty validation PENDING_T10, scientific_acceptance=false. Do not change
existing queue/mean/bootstrap numerical calculations in T8. Old report-rendering
helpers remain audit/render-only and must not imply that they reverified a model.

## 4. Probability and numerical contracts

### 4.1 Preserve the model's actual conditional law

Let eta be the existing feature-vector dot product clamped to [-20,20],
a=exp(eta), and sigma=max(0.05, model.dispersion). These are distribution
parameters, not a license to call a median a mean in downstream reports.

| Existing family | Law scored by T8 |
| --- | --- |
| `empirical` | Finite empirical law on existing stored samples, including repeated values |
| `token_linear` | Lognormal(mu=log(a), sigma=0.15), preserving current behavior |
| `lognormal`, `lognormal_q` | Lognormal(mu=log(a), sigma) |
| `gamma`, `gamma_q` | shape k=max(0.5,1/sigma²), scale theta=a*exp(sigma²/2)/k |
| `weibull`, `weibull_q` | k=max(0.5,1/sigma), lambda=max(1e-9,a*exp(sigma²/2)/Gamma(1+1/k)) |

`DistributionSpec` is a frozen record with `kind` in
`point|empirical|lognormal|gamma|weibull`, `parameters: tuple[float,...]`,
`support: tuple[float,...]=()`, `probabilities: tuple[float,...]=()`.
Parameter ordering: point(location), lognormal(mu,sigma), gamma(shape,scale),
weibull(shape,scale). Empirical uses support/probabilities and empty parameters.
Normalize duplicate empirical support deterministically; validate finite values,
nonnegative support and probabilities summing to one within 1e-12. A negative
mass is invalid, not clamped. Retain all positive online PMF masses.

Model→DistributionSpec adapter lives in `service_model.py`. Both its CDF and
scorer must use the same parameter conversion, tested against the previous CDF
over representative ordinary inputs. Stable `erfc`/`expm1` and direct gamma Q
evaluation are allowed numerical repairs; changing fit/feature semantics is not.
The old gamma helper must detect iteration exhaustion instead of quietly returning
an unconverged result. A P/Q helper may live in the new score module to avoid cycles.

### 4.2 CRPS identities and closed forms

For S>=0, y>=0, and finite first absolute moment, use

```text
CRPS(F,y) = integral_0^infinity (F(s)-1{s>=y})² ds
          = E|X-y| - 0.5 E|X-X'|,   X and X' independent with law F.
```

These standard representations are documented in [reference A](#5-references-and-oracle-values).
Use empirical-distribution CRPS (denominator n²), not the fair-ensemble estimator
with n(n-1). For weighted finite support:

```text
sum_i p_i |x_i-y| - 0.5 sum_ij p_i p_j |x_i-x_j|.
```

A sorted weighted-prefix implementation avoids quadratic work for large empirical
TRAIN samples; test it against the explicit double sum on small fixtures.

Closed forms to implement and independently test:

```text
Point mass at a: |a-y|.

Lognormal(mu,sigma), sigma>0:
  z=(log(y)-mu)/sigma, m=exp(mu+sigma²/2)
  y(2 Phi(z)-1) + 2m[1-Phi(z-sigma)-Phi(sigma/sqrt(2))].
  At y=0 use the limit 2m Phi(-sigma/sqrt(2)), not log(0).

Gamma(k,theta), k,theta>0; P is regularized lower incomplete gamma:
  y[2P(k,y/theta)-1] - k theta[2P(k+1,y/theta)-1]
  - theta Gamma(k+1/2)/(sqrt(pi) Gamma(k)).

Weibull(k,lambda), k,lambda>0; z=(y/lambda)^k, m=lambda Gamma(1+1/k):
  y[2(1-exp(-z))-1] - 2m P(1+1/k,z) + m*2^(-1/k).
```

Lognormal/gamma match the maintained source in reference B; Weibull follows
directly from E|X-y| and E[min(X,X')]=m*2^(-1/k). Document that derivation instead
of attributing it to a source that did not state it. At k=1 both gamma/weibull
must reduce to exponential CRPS. Compute gamma ratios using lgamma when needed.

Special-function inputs and final results must be finite/in-domain. Do not hide
negative scores, NaN or invalid CDFs with general clipping. A tiny negative roundoff
within the declared numerical error may be normalized to zero and reported;
larger negatives raise `CrpsNumericalError`. Sigma=0 is allowed only through an
explicit point-law limit, not division by zero or an unannounced dispersion floor.

### 4.3 Online mixture and conservative tail control

Build p_N once from the existing capped length PMF at fixed x,z,M. For FIXED_LENGTH
the law reduces to the N=M component. For NATURAL_EOS the law is

```text
F_online(s)=sum_N p_N F_N(s).
```

Score this distribution; **sum_N p_N CRPS(F_N,y) is generally wrong**, because it
omits cross-component terms. Do not pass actual output length to the online score.
Actual service time is the scoring target; actual N belongs only in oracle scoring.

Use exact finite-support scoring when applicable. For continuous mixtures, a
deterministic numerical integration of the squared mixture CDF is the baseline.
Optional analytic pair formulas are allowed only with independent tests; they
must not replace the mixture by a single fitted distribution.

For U>=y, the omitted tail satisfies the following bound derived here:

```text
R(U) = integral_U^infinity [1-F_online(s)]² ds
     <= sum_N p_N E[(X_N-U)+]
     <= B(U) = sum_N p_N E[X_N * 1{X_N>U}].
```

First inequality uses Jensen plus 0<=survival<=1. Compute B using stable upper
tail functions, not an observation-only cutoff:

```text
Lognormal: m * Phi((mu+sigma²-log(U))/sigma).
Gamma: k*theta * Q(k+1,U/theta).
Weibull: m * Q(1+1/k,(U/lambda)^k).
Finite support: sum of p_i*x_i for x_i>U.
```

Q is regularized upper incomplete gamma, evaluated directly in the far tail;
do not obtain tiny Q by subtracting a rounded P from one. For U=0 use the mean.
This bound is conservative in exact arithmetic; record numerical rounding/underflow
limitations rather than labeling floating-point calculations a formal proof.

Starting U depends on y AND all component scales; double until the bound meets
the allocated tail budget, or fail at the work cap. Split integration at y, all
declared point jumps, and component-scale landmarks. Use log-spaced scale panels
with near-zero coverage so narrow modes or widely separated components are not
missed on a huge interval. Validate sampled CDF values for finite range/monotonicity;
this is a diagnostic, not proof that an arbitrary callback is a CDF.

Implement bounded adaptive Simpson integration per smooth panel with absolute
error allocation, cached evaluations, and declared max work. Its interior error
is an **estimate**, distinct from the analytic omitted-tail bound. Never claim
rigorous total-error certification from Simpson refinement alone. Require
independent oracle agreement and refinement stability in tests.

### 4.4 Frozen accuracy/work policy

`CrpsPolicy` frozen fields:

```text
schema_version = paper1-crps-policy-v1
abs_tol_s = 1e-8
rel_tol = 1e-7
max_evaluations = 131072
max_depth = 30
max_tail_doublings = 80
selection_abs_cap_s = 1e-8
```

General target epsilon=abs_tol_s + rel_tol*abs(score_estimate). For SELECTION use
min(epsilon, selection_abs_cap_s), so large scales do not silently overwhelm the
existing six-decimal ranking. Allocate at most epsilon/4 to omitted tail, epsilon/2
to estimated interior error, and reserve the remainder for refinement/roundoff
diagnostics. If floating-point resolution or the work cap prevents that target,
raise rather than return a finite-looking ranking score.

`CrpsResult` fields: `value_s`, `method`, `error_estimate_s`, `tail_bound_s`,
`upper_s` (null for closed form), `evaluations`, `converged`, `policy_version`.
Closed form means algebraically exact, not exact floating arithmetic; use a
documented roundoff estimate, not a fabricated quadrature certificate.

Validate positive finite tolerances and positive integer work caps (reject bool).
Numerical failures use `CrpsNumericalError`; missing/unsupported support uses
`UnsupportedTailContractError`. Infinite first-moment or unavailable tail contract
is unsupported by this implementation—even though some CRPS integrals can exist
beyond that class. Do not claim a universal mathematical impossibility.

Selection keeps mean-per-run aggregation and the existing tie key. Record per-family
numeric diagnostics and failures. Fit failures remain explicit candidate failures;
an otherwise fitted candidate whose score cannot be resolved numerically must
block selection (`NUMERICAL_SELECTION_UNRESOLVED`), not be silently removed to
favor an easier-to-score family. If numerical uncertainty could cross a rounded
ranking bin, retry at a tighter fixed policy once; if the ranking is not stable,
fail explicitly without changing tie rules or inspecting FINAL.

Cache conditional parameters/PMF once per request feature key, not at every
integration node. Do not prune small masses without a separately bounded error.
No Monte Carlo CRPS or random scoring in model selection in T8.

## 5. References and oracle values

Sources inspected for this plan (accessed 2026-10-26):

- **A:** [scoringrules: CRPS representations and empirical-distribution scoring](https://github.com/frazane/scoringrules/blob/main/docs/crps_estimators.md).
- **B:** [scoringrules maintained closed-form implementation](https://raw.githubusercontent.com/frazane/scoringrules/main/scoringrules/core/crps/_closed.py), functions `lognormal`, `gamma`, `exponential`.
- **C:** [Jordan, Krüger and Lerch, Evaluating Probabilistic Forecasts with scoringRules, JSS 2019](https://www.jstatsoft.org/article/view/v090i12), DOI 10.18637/jss.v090.i12; methodological background.

Do not blindly copy the rendered lognormal API equation: the inspected API page
omitted the bracket's constant term and displayed a misleading Phi argument;
the maintained code and distribution documentation include the correct terms.
The independent reductions below must pass regardless of a source's typography.

Required independent cases (units seconds):

| Law / observation | Reference CRPS | Reason |
| --- | --- | --- |
| point100, y=1 | 99 | absolute error |
| point1, y=1.5 | 0.5 | absolute error |
| support(0,2), weights(1/4,3/4), y=1 | 5/8 = 0.625 | exact Fraction double sum; weighted component-score mean is 1, not 0.625 |
| Exp(scale2), y=1 | 0.4261226388505336944151981399647218138 | y-3theta/2+2theta*exp(-y/theta), Decimal50 |
| Exp mixture scales(1,10), weights(1/4,3/4), y=1 | 2.441160082034205667352406867686370661 | independent Eabs pair formula, Decimal50 |
| LN(mu0,sigma2), y=1 | approximately 0.826088662765524 | closed form; double-precision sanity value, not a high-precision oracle |

For the exponential mixture oracle use
E|X_i-X_j|=theta_i+theta_j-2theta_i*theta_j/(theta_i+theta_j), then the energy
representation. The Fraction/Decimal values above were calculated during planning;
they are synthetic numerical checks, not measured research data.

Additional reference strategy without new packages:

- Compare closed forms to a test-only independent integration of analytic CDFs,
  not calls to production `oracle_cdf` or the new scorer. Include gamma shapes
  0.5,1,2 (erf/exponential/Erlang identities), Weibull shapes0.5,1,2, lognormal
  sigma0.05,0.15,0.5,2 and multiple scales/observations.
- For broad lognormal mixtures, use an independent energy-form oracle with
  E|X_i-X_j|=m_i(2Phi(d_i)-1)+m_j(2Phi(d_j)-1), where
  d_i=(mu_i-mu_j+sigma_i²)/sqrt(sigma_i²+sigma_j²), and d_j swaps i,j.
- For equal-shape Weibull mixtures use
  E[min(X_i,X_j)]=Gamma(1+1/k)*(lambda_i^(-k)+lambda_j^(-k))^(-1/k),
  then E|X_i-X_j|=m_i+m_j-2E[min]. These are independent test derivations,
  not production quadrature reused as its own oracle.
- Reference integrals require their own convergence study at doubled resolution
  and an explicit tail bound. If independent agreement cannot be established,
  report the numerical blocker; do not manufacture expected values from the scorer.
- Standard tests require no SymPy/SciPy/mpmath/scoringrules installation. Optional
  external high-precision cross-checks need explicit dependency approval and are
  labeled supplementary; record versions if used.

## 6. Work packages and acceptance gates

### T8.0 — Baseline and mathematical counterexamples

**Files:** new worktree `.superpowers/sdd/2026-10-26-t8-model-freeze-crps/` and
`results/reports/nvidia-remediation-v1/t8-baseline.md`; test fixture file.
**Produces:** baseline file snapshots/hashes, actual test results, synthetic oracle
provenance and source references. Include untracked files explicitly.

- [ ] Read this plan, master T8, source/model dataclasses and accepted boundaries.
- [ ] Record status/HEAD and snapshot every file to be edited before editing it.
  Preserve T7 release/source hashes and eight historical checkpoints.
- [ ] Run existing analysis tests; record actual failures/warnings, not a passing
  test-count quota. Do not inspect real FINAL artifacts for baseline measurement.
- [ ] Reproduce point100/y1 observation-only truncation on synthetic inputs.
  Save the actual old result, not a predetermined decimal from prior prose.
- [ ] Implement test-only `make_t8_freeze_fixture()` returning genuine fitted
  synthetic models/selection/context plus separately saved expected digest values;
  no production fixture flags or fake successful verification helpers.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis/test_service_models.py tests/analysis/test_evaluation.py
```

**Gate:** immutable baseline available; no real FINAL read or unrelated edit.

### T8.1 — Canonical manifest payload and winner validation

**Files:** `service_model.py`, service tests, T8 fixtures.
**Interfaces:** `FreezeContext`, manifest v2, payload/verification/freeze APIs in §2.

- [ ] RED: supplied model differs from winner despite same family; changed actual
  family, weights, dispersion, samples, length scaling/contract, feature order,
  aliases, CRPS policy, source digest or deadlines with stale stored SHA.
- [ ] RED: fresh recomputed stored SHA still rejected against old external SHA;
  malformed/legacy schema and nonfinite/bool numeric inputs rejected.
- [ ] Implement explicit canonical serialization and structural validation, then
  update synthetic fixture call sites to provide FreezeContext. Do not weaken
  legacy tamper tests merely because the manifest schema changed.
- [ ] Test dict insertion-order invariance and feature-array order sensitivity.
  Freeze must deep-snapshot input mappings; modifying a caller mapping cannot
  silently mutate the frozen artifact.
- [ ] GREEN and independent comparison of expected serialized field coverage
  against every model/contract dataclass field.

```python
def test_t8_changed_service_rejected_with_original_external_anchor():
    from dataclasses import replace
    manifest, expected = make_t8_freeze_fixture()
    changed = replace(manifest.service_model,
                      dispersion=manifest.service_model.dispersion + 0.1)
    tampered = replace(manifest, service_model=changed)
    with pytest.raises(ManifestIntegrityError):
        verify_model_manifest(tampered, expected)
```

Define the shared error once in service_model (or a tiny existing common location)
and re-export it from evaluate to preserve imports; do not introduce circular imports.
Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py -k 'manifest or freeze or winner'`.

### T8.2 — Atomic freeze artifacts and pre-FINAL verification

**Files:** `service_model.py`, `evaluate.py`, evaluation tests/fixtures.
**Interfaces:** bundle writer/loader, mandatory expected anchor, file evaluator.

- [ ] RED: tamper receipt/manifest/source/contract and prove zero FINAL iteration
  and zero FINAL file opening; missing external anchor also blocks access.
- [ ] RED: receipt and manifest both changed but original expected receipt SHA
  retained; duplicate JSON keys, symlink/occupied output, interrupted publication.
- [ ] Implement one complete no-replace bundle publication; verify receipt bytes
  and recompute manifest before constructing/using evaluation inputs.
- [ ] Add frozen-deadline equality check and explicit pending T9/T10 report scope.
  Update synthetic tests to pass an independently captured freeze anchor.
- [ ] Keep renderer provenance honest: rendered v1 reports remain legacy/audit;
  no manufactured v2 model verification from a report's digest string alone.
- [ ] GREEN: valid synthetic round-trip works; all failures preserve existing bytes.

```python
class UnreadableFinal:
    def __iter__(self):
        raise AssertionError("FINAL iterated before verification")
    def __len__(self):
        raise AssertionError("FINAL sized before verification")
    def __getitem__(self, key):
        raise AssertionError("FINAL indexed before verification")

def test_t8_bad_anchor_does_not_touch_final():
    manifest, _ = make_t8_freeze_fixture()
    with pytest.raises(ManifestIntegrityError):
        evaluate_final(manifest, UnreadableFinal(),
                       expected_manifest_sha256="0" * 64)
```

Add a file equivalent that records `Path.open` only for the explicit temporary FINAL
paths while leaving manifest/receipt IO real. No broad mock returning verification=True.
Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py tests/analysis/test_evaluation.py`.

### T8.3 — Distribution adapters and single-law CRPS

**Files:** new `probability_scores.py`, `service_model.py`, new score tests.
**Interfaces:** DistributionSpec/CrpsPolicy/CrpsResult and single-law scorer.

- [ ] RED: exact point/weighted empirical cases, lognormal boundary y0,
  gamma/Weibull k1 reduction, invalid CDF/parameters, special-function exhaustion.
- [ ] Implement the §4.1 adapter preserving existing laws; compute stable CDF/SF
  and closed forms. Do not rename median-derived outputs in evaluate (T9).
- [ ] Weighted empirical exact/sorted implementation must match the independent
  Fraction double sum including duplicated support and point-law limits.
- [ ] Independently compare closed forms to reference integration over the test
  parameter grid; include scaling identity CRPS(cX,cy)=c CRPS(X,y), c>0.
- [ ] GREEN: numerical values meet declared tolerance; failure paths return no
  valid-looking score and no blanket clipping.

```python
def test_t8_gamma_and_weibull_reduce_to_exponential():
    expected = 0.4261226388505336944
    policy = CrpsPolicy()
    for law in (DistributionSpec("gamma", (1.0, 2.0)),
                DistributionSpec("weibull", (1.0, 2.0))):
        result = crps_distribution(law, 1.0, policy=policy)
        assert result.value_s == pytest.approx(expected, abs=1e-10)
```

Run: `.venv/bin/pytest -q tests/analysis/test_probability_scores.py -k 'single or empirical or exponential or invalid'`.

### T8.4 — Online mixtures, tail budgets and bounded numerical failure

**Files:** score module, compatibility wrapper, score tests.
**Interfaces:** mixture scorer and support/tail-aware callable wrapper.

- [ ] RED: weighted point mixture must score0.625, not1; the exponential mixture
  must match §5; a one-component mixture equals the corresponding single law.
- [ ] RED: default unannotated point100 callback must raise missing-tail error;
  explicit support100/breakpoint100 scores99 at y1. Upper bound4 alone is rejected.
- [ ] Implement mixture SF/CDF evaluation with cached components/PMF and the
  conservative first-tail-moment bound. Add adaptive finite-interval work with
  explicit discontinuities and scale landmarks; no silent mass pruning.
- [ ] RED/GREEN broad-tail LN sigma2, Weibull k0.5 and widely separated mixture
  scales versus independent energy-form oracles. Bounds must account for even
  low-probability distant components.
- [ ] Force work exhaustion, nonfinite bound, callback range error, missing finite
  moment and precision limit: return a clear exception, never a finite score.
- [ ] Record diagnostics and refinement stability. Estimated quadrature error
  is not a statistical confidence interval or rigorous integration certificate.

```python
def test_t8_online_mixture_is_not_average_component_crps():
    laws = (DistributionSpec("point", (0.0,)), DistributionSpec("point", (2.0,)))
    got = crps_mixture(laws, (0.25, 0.75), 1.0, policy=CrpsPolicy())
    assert got.value_s == pytest.approx(0.625, abs=1e-12)
    assert got.value_s != pytest.approx(1.0)
```

Run: `.venv/bin/pytest -q tests/analysis/test_probability_scores.py`.

### T8.5 — Selection integration without changing research semantics

**Files:** `service_model.py`, service/evaluation tests, fixtures.
**Consumes:** reliable oracle/online score and frozen scoring policy.

- [ ] Route selection through typed scorer. Actual N only in oracle; online uses
  features/state/cap and the TRAIN-fitted length model, with target y for scoring.
- [ ] Preserve one mean per run then equal-run mean, candidate order and tie key.
  Test unequal run sizes so pooled-request weighting cannot accidentally pass.
- [ ] Inject a numerical scorer failure for an otherwise fitted candidate; ensure
  the selector does not silently choose another family. Preserve explicit fit
  failure reporting without using broad exceptions to conceal numeric failures.
- [ ] Test fixed-length degeneration, task aliases, `_q` parameters, and stability
  at tighter tolerances. Changing actual N while keeping online inputs/y fixed
  cannot change the online score. Changing training length model legitimately can.
- [ ] Extend SelectionReport with score policy/mode/provenance diagnostics required
  by freeze; all new fields are included in canonical payload.
- [ ] Compare old/new scores on synthetic data only. Changed winners are recorded
  with reason/version; do not tune the corrected scorer to retain the old winner.

```python
def test_t8_numeric_failure_cannot_silently_drop_candidate(monkeypatch):
    train, selection, length = make_t8_selection_fixture()
    # Patch only the numerical scoring boundary to raise for a named fitted family;
    # fitting, aggregation and selector error handling remain real.
    with injected_score_failure(monkeypatch, family="gamma"):
        with pytest.raises(CrpsNumericalError):
            select_service_family(train, selection,
                                  families=("lognormal", "gamma"), length_model=length)
```

`make_t8_selection_fixture` and the context manager `injected_score_failure` live
only in `tests/analysis/t8_fixtures.py`; the latter wraps the actual adapter/scorer
boundary and must prove the gamma path was reached. No test-only production flag.
Run: `.venv/bin/pytest -q tests/analysis/test_service_models.py tests/analysis/test_probability_scores.py tests/analysis/test_evaluation.py`.

### T8.6 — Regression, mathematical review and handoff

**Files:** T8 reports, master plan link/status, release inventory/hash only.
**Produces:** `T8_OFFLINE_READY_FOR_EXTERNAL_REVIEW`, not scientific readiness.

- [ ] Register the new production score module in release source inventory;
  regenerate descriptor. Do not overwrite frozen historical source bundles or
  promote weights/image/qualification statuses.
- [ ] Run targeted and full analysis tests; release staging/integration tests after
  inventory changes. Report actual counts and skipped tests separately.
- [ ] Verify source/manifest consistency, no-change historical hashes, and no real
  FINAL access. Preserve original test assertions outside the intentional API changes.
- [ ] One independent reviewer covers both canonical integrity and mathematics.
  Request exact file/line evidence; fix grouped issues in a batch. Review rounds
  2/3 are delta-only; unresolved third-round issues stop implementation.
- [ ] Save `t8-implementation-report.md`, `t8-mathematical-validation.md`,
  `t8-independent-review.md`, `t8-test-results.json`, `t8-migration-and-limitations.md`
  under `results/reports/nvidia-remediation-v1/`.
- [ ] SDD folder contains baseline files/hashes, final hashes, full untracked-inclusive
  patch, fix-only patches by round and actual command/exit transcripts. Replay each
  patch against its baseline in a temporary directory, compare exact final bytes.
- [ ] Update master T8 checkboxes only for demonstrated results; keep T9/T10 pending.
  Run `graphify update .` AST-only after code edits. Do not execute any other task.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis/test_probability_scores.py tests/analysis/test_service_models.py tests/analysis/test_evaluation.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/analysis
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_operator_workflow.py
.venv/bin/ruff check --no-cache analysis/main/service_model.py analysis/main/probability_scores.py analysis/main/evaluate.py tests/analysis/test_service_models.py tests/analysis/test_probability_scores.py tests/analysis/test_evaluation.py tests/analysis/t8_fixtures.py
PYTHONDONTWRITEBYTECODE=1 bash environment/nvidia/build-release.sh --verify-context-only
git diff --check
graphify update .
```

## 7. Completion and stop checklist

- [ ] Payload covers every predictive field/policy, selected model and source identity.
- [ ] External anchor + rehashed content are checked before any synthetic FINAL access.
- [ ] Missing provenance/legacy artifacts cannot be silently promoted to verified v2.
- [ ] Atomic freeze publication preserves existing evidence and survives failure injection.
- [ ] Every supported family and mixture meets independent reference tests.
- [ ] Unknown tail/work exhaustion/nonfinite moments produce explicit unsupported/failure.
- [ ] Online CRPS uses the mixture law, with no actual output-length leakage.
- [ ] Equal-run aggregation and six-decimal/complexity tie rule remain unchanged.
- [ ] Numerical failures cannot bias selection through silent candidate removal.
- [ ] T9/T10 pending scope is visible; no fabricated S0 calibration or scientific pass.
- [ ] Source inventory, regression, mathematical review and replayable diff are complete.

Stop for required new dependency, genuinely unresolved numerical tolerance,
needed scientific amendment, unexpected conflict with user changes, or a third
unresolved review round. Report the minimal counterexample and bounded options.
Do not ask the user after each ordinary passing work package; complete all safe
in-scope work before the single implementation handoff.

## 8. Prompt to give Antigravity

```text
Implement the complete T8 plan at:
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/docs/plans/2026-10-26-t8-model-freeze-crps-implementation-plan.md

Use the existing paper1-wp0-wp1 worktree. Read the plan and references first.
Complete T8.0–T8.6 sequentially with RED/GREEN evidence and independent final
mathematical/code review. Use synthetic data only: do not open real FINAL.
Do not change the research families, fitting semantics, tie rules, queue models,
bootstrap, acceptance thresholds, or accepted T1–T7 runtime behavior.
No stage/commit/push, dependency install, Docker/GPU/model download or provider action.
Freeze complete model/policy/source content against an external anchor; compute
CRPS for the actual online mixture, not a weighted mean of component scores.
Do not hide failed numerical scoring by dropping candidates or clipping bad values.
Retain old artifacts as audit-only and keep T9/T10 plus live gates pending.
Save baseline, actual test outputs, numerical oracle report, full and fix-only
diffs, independent review and limitations at the specified paths. Maximum three
review/fix rounds; later rounds examine only their delta. Stop for genuine scope,
dependency or mathematical blockers. Hand all artifact paths back for Codex review.
```
