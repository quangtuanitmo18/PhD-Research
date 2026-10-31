# Mac client-latency fit — exploratory spike

Date: 2026-09-23. User authorized exploratory fitting after the completed WP2-A pilot.
Scope: **EXPLORATORY_CLIENT_LATENCY_ONLY**. This supplements the engineering report; it neither reclassifies raw PILOT_DEBUG data nor changes the frozen research protocol. No new inference was run.

Use this checked snapshot for reproduction. The parent directory retains the initial calculation snapshot. Import/style and loop-binding lint findings were corrected in these scratch scripts; rerunning produced exactly identical numerical results and source-data provenance (only the analysis-script hash changed). All three checked scripts pass Ruff.

## Main finding

A simple additive token model is a useful starting point for predicting client completion time in this synthetic, sequential Mac workload. Its transfer to the other run is imperfect, and a simple lognormal residual model is under-calibrated. This is not an accepted service-time CDF, queueing model, or publication-ready scientific validation.

## Data and selection fixed before fitting

- Three existing runs: 240 measurement requests per seed (720 total). All 640 warm-up rows excluded, not deleted. All 30 raw checksum entries verified before analysis and again during independent verification.
- Fit and select on seed29 only (240 rows). Primary cross-run evaluation: seed47 (240). Seed11 is a separate sensitivity result because its pre/post captures disagree on power source.
- Five development folds on seed29. Fold = floor((variant_index mod 10)/2). Every related variant across all four input lengths and three caps stays together; each fold contains both synthetic task families. No row-random split.
- No identical prompt hashes cross seeds29/47 or29/11. All runs nevertheless share task templates and padding; this is not unseen-task generalization. Sequential variants also mean task family and time are not independently randomized.
- Seed47 was withheld from fitting/model selection in this spike, but earlier engineering summaries had already been inspected. It is not a pristine blinded final scientific test set.
- Fixed candidates: constant, additive token-linear, additive plus input-output interaction, and log-log power model. OLS is used for additive/interaction candidates; power fits log latency with training-only smearing for point prediction.
- Selection: choose the candidate with fewest coefficients within 5% of best grouped-development RMSE; fixed candidate order breaks ties. No candidate was chosen based on evaluation47 scores. No additional candidate was tried after seeing those scores.

## Selected point-prediction formulas

Let L = input tokens, N = actual output tokens, M = output cap. Times below are seconds; coefficients fit only on seed29.

### Actual-output diagnostic

    T_hat_client = -0.04509226 + 0.002098213 L
                   + 0.020568962 N + 0.00000830162 M

The extra information N is known after generation. This is an oracle-like client-latency diagnostic, NOT the matched admission-time oracle in the research spec. Its input slope is about 2.10 ms/token and output slope about 20.57 ms/token in this fit; these are regression associations, not isolated prefill/decode measurements or causal constants. The small cap coefficient is retained, not removed after test inspection.

### Pre-generation cap-only baseline

    T_hat_client = 1.07614941 + 0.001986941 L + 0.005830435 M

This directly predicts client latency from pre-generation token metadata. It is NOT the spec's admission-online service model and does not implement the discrete output-length mixture. The diagnostic-versus-cap difference alone does not isolate all sources of output-uncertainty error.

Do not extrapolate either formula beyond this data/configuration. The diagnostic fit has a negative intercept; global positivity is not guaranteed, although all observed/development/evaluation predictions are positive. Do not insert it into a service-time simulator as a generally valid service law.

## Candidate comparison

| Information | Candidate | Seed29 grouped CV RMSE, s | Seed47 RMSE, s | Seed47 MAPE |
| --- | --- | ---: | ---: | ---: |
| Constant | Mean only | 3.7653 | 4.5974 | 108.54% |
| Actual output | Additive, selected | 0.3539 | 1.0954 | 11.29% |
| Actual output | Interaction | 0.3487 | 1.0702 | 10.64% |
| Actual output | Power | 1.9330 | 2.4324 | 21.11% |
| Cap only | Additive, selected | 1.5457 | 2.0840 | 29.22% |
| Cap only | Interaction | 1.5472 | 2.1073 | 27.88% |
| Cap only | Power | 2.3594 | 2.7273 | 37.09% |

The interaction model only improves development RMSE by about 1.5%, so the predeclared simplicity rule chooses additive. Do not pick interaction merely because its evaluation score is slightly better.

Selected diagnostic model on seed47: MAE 0.6693 s, RMSE 1.0954 s, MAPE 11.29%, R-squared 0.9425, mean bias -0.6548 s (prediction minus observation). Mean observed latency is 5.5881 s versus predicted 4.9333 s. Global R-squared is dominated partly by the range of token lengths; several within-cell R-squared values are negative, and every cell has negative mean bias. It does not establish well-calibrated per-cell predictions.

Seed11 sensitivity: diagnostic MAE 0.1772 s, RMSE 0.3491 s, MAPE 4.19%. This better agreement does not make seed11 a controlled-power replicate or justify selecting it instead of seed47.

## Trial stochastic model — not accepted

For each selected point predictor, fit development out-of-fold log ratios:

    log(T_client / T_hat_client) approximately Normal(mu, sigma^2)
    F_trial(t | features) = Phi((log(t / T_hat_client) - mu) / sigma), t > 0

This is a constant-scale multiplicative lognormal residual approximation. Its base T_hat is a point predictor; after residual correction it is not automatically the distributional mean. The trial mean is T_hat * exp(mu + sigma^2/2). OOF residuals share the model-selection development set; there is no separate calibration run or coverage guarantee.

| Base predictor | mu | sigma | Nominal 90% interval coverage on seed47 | Mean interval width |
| --- | ---: | ---: | ---: | ---: |
| Actual-output diagnostic | 0.01068 | 0.08325 | 60.0% | 1.370 s |
| Cap-only baseline | -0.06288 | 0.33435 | 87.9% | 5.520 s |

The sharper diagnostic distribution under-covers substantially: 144/240 instead of the nominal 216/240. Its nominal95% coverage is only71.7%. Thus a useful mean structure does NOT imply a suitable stochastic model. The cap-only distribution is much wider; its near-nominal aggregate coverage alone is not evidence of conditional calibration or suitability for queue propagation.

Diagnostic log residuals correlate with request order (about0.383 on seed47). By successive60-request blocks, mean biases are -0.443,-0.393,-0.933,-0.850s. This signals a run/time-related mismatch worth investigating, but does not identify thermals, power, task content or any other cause. Thermal telemetry is unavailable; do not insert observed future timings/run offsets into predictions to erase this mismatch.

No p99 precision, confidence interval based on IID requests, all-attempt deadline reliability, or research-design adequacy pass is claimed. Only two sampled-AC runs and shared synthetic templates are available.

## Queueing boundary

Not yet empirically validated. All requests were sent sequentially; there is no controlled open-loop arrival-rate experiment and no measured initial engine waiting W or in-service residence S. One outstanding client request does not prove W=0. The fit estimates T_client, not S.

An M/G/1 or serial-FCFS code check can be built with a separately declared hypothetical service law. For Q0, E[W0] = lambda E[S0^2] / (2(1-lambda E[S0])) requires the isolated qualified service law S0, Poisson arrivals, IID service, FCFS and stability. This spike does not supply qualified S0 or validate those assumptions for the live engine. Feeding the current client fit into it would be a toy scenario, not a measured prediction for MLX/vLLM. No queue numbers are produced here.

Next: preserve this fit as a baseline candidate, investigate cross-run residual structure on development data, and qualify request-attributed server timing/admission state before scientific service fitting and open-loop queue validation. More elaborate distributions should not be tuned repeatedly to the same seed47 outcomes; reserve new evaluation data after redesign.

## Reproduction and verification

Files in this folder are scratch-analysis snapshots, not production modules:

- export_evidence.py: reads existing raw Parquet, verifies all checksums, exports measurement-only evidence.json.
- analyze.py: NumPy least squares, grouped selection, fixed cross-run evaluation, trial residual intervals; produces results.json exclusively.
- verify.py: independent standard-library recalculation of selected-model predictions/errors, OLS normal equations, interval coverage and raw hashes.
- results.json: full coefficients, all scores, per-cell/block diagnostics and provenance.

Run scripts in a new scratch folder because generated outputs use exclusive creation. From the Paper1 project root: use .venv/bin/python for export_evidence.py and verify.py; use .venv-mlx/bin/python for analyze.py (NumPy is already installed there). No model is imported or inference launched. Runtime: Python3.12.14, NumPy2.5.3, PyArrow25.0.1. No dependency was installed.

Checks passed: exact synthetic-linear recovery; grouped no-leakage assertions; zero exact prompt-hash overlap; independent selected-metric/coverage recomputation; all30rawhashes intact. Existing production code/config/protocol were not modified. The production test suite was not rerun for this scratch-only analysis.
