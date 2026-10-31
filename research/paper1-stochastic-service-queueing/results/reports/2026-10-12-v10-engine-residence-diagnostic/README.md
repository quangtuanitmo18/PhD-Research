# V10 engine-residence diagnostic

`DIAGNOSTIC_EXECUTED` and `MODEL_CALIBRATION_UNESTABLISHED` are separate outcomes.
This is `EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY`, preserving the auxiliary
`mlx-instrumented-v1` evidence class. It is not `QUALIFIED_MAIN`, an acceptance
test of a service law, a model-selection exercise, or a queueing result.

## Contents and reproduction

- `analyze.py`: immutable input gate, grouped evaluation, diagnostics and no-replace publication.
- `residence_math.py`: small pure-standard-library numerical core, isolated from files and folds.
- `test_analysis.py`: independent numerical examples, synthetic recovery and integrity tests.
- `verify.py`: read-only digest checks, independent score bookkeeping and exact replay.
- `results.json`: canonical sorted-key JSON; all folds, training identities, parameters,
  convergence records, scores, residual diagnostics, provenance and descriptive fits.
- `predictions.jsonl`: canonical out-of-block predictions, distribution parameters,
  feature vectors, training blocks, outcomes, intervals, PIT and residuals.

From this directory, Python 3.11 or 3.12 with no additional package is sufficient:

```sh
python3 test_analysis.py -v
python3 verify.py
```

The original publication command is `python3 analyze.py`. It refuses to replace
either existing output. To reproduce into a new empty scratch directory, use
`python3 analyze.py --output /absolute/new/scratch/directory`, then
`python3 verify.py --directory /absolute/new/scratch/directory`. Outputs contain
no wall-clock run time or random fitting seed. Exact replay is checked in the
same Python/libm environment; cross-platform floating-point bytes may differ.
The numerical core is separated solely to make its distribution/optimizer tests
independent of source access and block bookkeeping. There are no runtime MLX,
NumPy, SciPy, plotting or inference dependencies and no live calls.

## Immutable population and estimand

The independently approved export is
`results/derived/mei-v10-mlx-instrumented-v1/`. The exact manifest, timing table,
README and exporter source are pinned by SHA-256. The pinned manifest binds the
four V10 root artifacts, six C validation reports and six C bundle manifests;
each six-file bundle is rehashed and size-checked. Provenance inventory and its
aggregate digest are persisted. All these checks run before fitting and again
after calculation; the verifier repeats them. Source paths and hashes are in
`results.json.source.inventory`.

There are 96 distinct exported C requests. Exactly 24 recorded `SETUP` requests
(four per launch) are excluded by label, never by time. The remaining 72
successfully completed measured requests are 24 sequential and 48 burst, in six
whole restart/time macro-blocks. Each block contains four sequential requests
and two drained four-request burst groups. All IDs and 24 exclusions are retained.
No failures, censored durations, high residuals or additional rows are silently
dropped. Any count, digest or timing-identity mismatch aborts analysis.

The response is seconds of host-visible logical engine residence:

`S_res = (GENERATION_FINISHED - FIRST_ADMITTED) / 1e9`.

The table's audited millisecond durations are divided by 1000. This is residence
including sharing and scheduling interruptions, not exclusive GPU time, kernel
time, or isolated prefill/decode cost. Descriptive engine wait `W`, total engine
duration `T=W+S`, and client total duration remain separately labeled. Absolute
client and engine timestamps are never subtracted. Within-group finish horizons
use one engine clock and are expressed relative to the first group enqueue.
This table does not export first-raw-token boundaries, so no new TTFT/TPOT or
frontend timing reconstruction is attempted here.

Every actual output is `N=32`, every cap is `M=32`, and every finish reason is
`length`. NATURAL_EOS at temperature zero under this cap is not a qualified
forced-length mode or uncapped natural-output law. An output-length coefficient
is unidentifiable. There is no fitted output-length law or oracle/online gap
claim. The old `CLIENT_ONLY` pilot and invalid V2–V9 runs are not read or pooled.

## Fixed candidates and information contract

Sequential and burst are fitted separately. `x=(Lin-64)/192` is an indicator for
the two observed input lengths, not evidence of a scaling law. Fixed candidate
order is retained; no winner is selected.

| Candidate | Sequential | Burst |
| --- | --- | --- |
| B0 empirical | Training stratum empirical distribution | Same |
| B1 token point | `a+b*x` | `a+b*x` |
| B1 state point | Not fitted (state constant) | `a+b*x+c*(C_adm-1)` |
| Primary LogNormal | `log(mu)=a+b*x` | `log(mu)=a+b*x+c*(C_adm-1)` |
| LogNormal no-state ablation | Not duplicated | `log(mu)=a+b*x` |
| Gamma sensitivity | Primary mean link | Primary mean link |
| Weibull sensitivity | Primary mean link | Primary mean link |

`mu` always means arithmetic conditional mean in seconds. LogNormal log-location
is `log(mu)-sigma^2/2`, Gamma scale is `mu/k`, and Weibull scale is
`mu/Gamma(1+1/k)`. Each fitted stratum has one constant dispersion/shape. There
are no mixtures, shifts, state-dependent scales, fitted family features, feature
searches or post-hoc interval calibration. Block, C order, task family, sequence,
wait, total duration and future events are diagnostics only, never predictors.

Sequential has `(C_adm,Q_adm)=(1,0)`. In bursts `C_adm+Q_adm=4` exactly, with
states `(1,3),(2,2),(3,1),(4,0)`. Fitting both is redundant; C's coefficient is
only an association with this fixed admission pattern, not a causal concurrency
speedup. Later admission partitions a nearly common completion horizon into W
and S, and future admissions may affect the first admitted request too.

## Fitting and failure policy

Empirical moments/order statistics use training rows only. Point fits use
ordinary least squares with partial-pivot normal equations on the fixed
two/three-column full-rank design. Negative point predictions are flagged,
never clipped, and point models have no claimed distribution or intervals.

LogNormal uses its closed-form MLE: regress `log(S)` on the design, estimate
`sigma^2` with the MLE divisor n, and add `sigma^2/2` to the intercept to obtain
the arithmetic-mean link. The prespecified coefficient box is `[-8,8]`, with
`sigma` in `[0.001,2]`. Boundary/out-of-box results are flagged as unsuccessful;
they are not represented as interior converged MLEs.

Gamma and Weibull use a single deterministic projected Nelder–Mead likelihood
fit. Initial mean coefficients come from the LogNormal calculation; initial
shape is `1/sigma^2` or `1.28254983/sigma`, respectively. Coefficient bounds are
`[-8,8]`; shape bounds are `[0.05,10000]`, optimized on log shape. Simplex step
is 0.05; max iterations 4000; simultaneous simplex parameter/objective spread
tolerances are `1e-8`/`1e-10`. These settings are fixed before fitting. There are
no random or favorable restarts. Initialization, objective, iteration count,
boundary coordinates and convergence are persisted. Finite last iterates of
failed/boundary fits are retained with explicit warnings, never quietly omitted
or promoted to valid fits. Convergence is numerical, not proof of global optimum.

## Evaluation and scores

Six leave-one-macro-block-out folds each train on five C launches. Training/test
sizes are 20/4 sequential and 40/8 burst. Whole bursts and all siblings remain
within their block. A prediction records its held-out block, training blocks,
fit ID and feature vector; each fit records exact training IDs. The 456 prediction
records comprise five candidates for 24 sequential rows and seven for 48 burst
rows. All-data coefficients are stored only at
`descriptive_all_data_not_evaluation` for formula illustration; they never
generate evaluation predictions.

`scores.<stratum>.<candidate>` contains exact denominators, six held-out block
scores, equal-block mean/range, pooled out-of-block scores, and paired
candidate-minus-B0 differences. Headline RMSE is the mean of six block RMSEs;
the pooled RMSE is separately named. Means are paired with RMSE and signed bias
(prediction minus observation); medians with MAE. No overall arbitrary 24:48
mixture is advertised as a workload estimate.

CRPS is the analytical proper score `E|X-y| - E|X-X'|/2` in seconds:

- Empirical: average absolute error minus half the average pairwise distance.
- LogNormal: `y(2Phi(z)-1)-2mu[Phi(z-sigma)+Phi(sigma/sqrt(2))-1]`,
  with `z=(log(y/mu)+sigma^2/2)/sigma`.
- Gamma: `y(2F_k(y)-1)-2mu*P(k+1,ky/mu)+mu`
  `-mu*Gamma(k+1/2)/(sqrt(pi)*Gamma(k+1))`.
- Weibull: `y(2F(y)-1)-2mu*P(1+1/k,(y/scale)^k)+mu*2^(-1/k)`.

`P` is regularized lower incomplete gamma, evaluated by a series below `k+1`
and a continued fraction above it, tolerance `2e-14`, hard limit 10000
iterations. Gamma quantiles use a bounded bracket search and 90 bisections;
other parametric quantiles are analytic. Independent tests compare CRPS to two
resolutions of direct CDF integration and check exponential identities, inverse
CDF consistency and simple synthetic parameter recovery.

Negative log predictive density uses fixed second units and can be negative.
It is undefined (JSON null), not smoothed, for empirical and point baselines.
Point-only candidates also have null CRPS, PIT and interval scores; no artificial
tail is assigned. Central 50/80/90 intervals use closed endpoints (`lo <= y <= hi`)
with hit counts, denominators and widths, including input/state strata. Empirical
intervals use inverse ECDF quantiles; its midpoint PIT retains `[F(y-),F(y)]`
and is not interpreted as a continuous-uniform PIT. PIT histograms, ECDF values
and KS discrepancies are descriptive only; no IID p-values are reported.

Residual and conditional summaries cover fitted mean, input length, family,
C/Q, request sequence, engine enqueue time, block, C order and burst identity.
Within-burst admission-ordered residual vectors, mean residuals and mean
pairwise products expose co-movement without pretending to estimate an IID
intraclass law. S–W correlation, W+S and group finish-horizon facts are retained.
Leave-one-block influence on descriptive S means and per-block score ranges
show sensitivity; no row bootstrap or IID confidence interval is used.

## Interpretation boundaries

There are six dependence blocks, not 72 independent replications, and even
cross-block independence is unestablished. The six-fold training sets overlap.
The finite six-block study shares one non-NVIDIA Mac/environment; thermal-warning
information is unknown. Four setup requests do not establish stable research
warm-up. Sequential requests precede bursts, confounding regime with phase/time.
Distinct prompt hashes do not remove synthetic-template dependence.

This report establishes neither precise p95/p99 behavior, calibrated tails,
service-law adequacy, causal concurrency effects, an output-length effect nor a
real-world oracle/online gap. It does not establish stationarity, Poisson load,
IID isolated service or an admission-rule model. Engine wait is nonzero even in
sequential runs. No queue model, deadline reliability, M/G/1 prediction, Model B
escalation, fresh inference or main-evidence promotion is performed. Favorable
point scores can coexist with poor or inconclusive held-block coverage.

General scoring reference: Gneiting and Raftery (2007),
[Strictly Proper Scoring Rules, Prediction, and Estimation](https://doi.org/10.1198/016214506000001437).
The scientific restrictions are the approved 2026-10-12 V10 exploratory
residence design; the exact exported population is independently audited.
