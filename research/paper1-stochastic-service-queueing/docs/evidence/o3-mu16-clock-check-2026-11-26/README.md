# O3: μ̂(16) from `mu16_from_trace` against the analysis estimator on the rental-1 K16 traces (2026-11-26)

Reviewer request O3 (review of release `83dd821e`): run `mu16_from_trace` and the analysis estimator on the rental-1 K16 traces offline and report the relative difference. Offline only, no GPU.

- Code: `feature/paper1-v4-run-limits` at `9643df1` (release `83dd821e`), `src/paper1/nvidia_capacity_cl.py::mu16_from_trace` and `analysis/main/service_rate.py::occupancy_counts` with the window of `analysis/preregistered/diagnostics_v4.py::run_window`.
- Input: `~/paper1-results/nvidia-campaign-v4-pilot-rental1/analysis-extract-001/raw/` (bundle SHA-256 checked against the ledger by `read_run`), runs `main7b-CL-MIX1-K16-NATURAL_EOS-seed11` (TRAIN) and `-seed47` (SELECTION). Each has 220 requests and 660 trace events.
- Script and full output: `o3.py`, `o3.json` in this directory. Neither contains prompt or output text.

## Premise correction: both estimators use the same clock

The request assumed the analysis estimator uses native ns. It does not. Both replay `monotonic_ns`:
- `service_rate._replay` reads `monotonic_ns`;
- `mu16_from_trace` restates that replay and says so in its docstring.

The traces carry `native_queued_ns`, `native_scheduled_ns` and `native_output_envelope_ns`, but neither estimator reads them. So a clock difference cannot arise. The only difference between the two is the **window**:
- `mu16_from_trace` skips the first 100 completions and stops before the drain;
- `run_window` runs from the first event to the last terminal event.

## Results (verified by running)

| Run | Estimator, window | D16 | τ16 (s) | μ̂(16) (rps) | Rel. diff. against `mu16_from_trace` (skip 100) |
|---|---|---|---|---|---|
| seed 11 (TRAIN) | `mu16_from_trace`, skip 100 | 84 | 26.943 | 3.11773 | — |
| seed 11 | analysis, same window | 84 | 26.943 | 3.11773 | 4.3e-16 |
| seed 11 | analysis, `run_window` (full) | 151 | 47.661 | 3.16822 | 1.62 % |
| seed 11 | `mu16_from_trace`, skip 0 | 151 | 47.661 | 3.16822 | identical to the analysis full window (4.2e-16) |
| seed 47 (SELECTION) | `mu16_from_trace`, skip 100 | 84 | 22.995 | 3.65293 | — |
| seed 47 | analysis, same window | 84 | 22.995 | 3.65293 | 2.4e-16 |
| seed 47 | analysis, `run_window` (full) | 150 | 48.177 | 3.11353 | 14.77 % |
| seed 47 | `mu16_from_trace`, skip 0 | 150 | 48.177 | 3.11353 | identical to the analysis full window (7.1e-16) |

## Reading

- **Same window, same trace: the two implementations agree to floating-point rounding** (relative difference ≤ 7e-16). The restated replay in `mu16_from_trace` is equivalent to `occupancy_counts` on these traces.
- **The windows differ: 1.6 % (seed 11) and 14.8 % (seed 47).**
  - These pilot runs are short: 220 requests, and only 84 completions at k = 16 after the 100-completion skip. That gives a relative SE of about 1/√84 ≈ 11 % per estimate.
  - Seed 47's two halves already differ by 10 % inside the skip-100 window, and by 40 % over the full window.
  - So the 14.8 % is mostly sampling noise plus the warm-up part of the trace. It is not a bias of either implementation. *Inferred:* the Poisson-like SE ignores autocorrelation of completions.
  - A qualification run of 1 600 completions has a relative SE of about 2.5 %.
- **Note for the reviewer (inferred, not a request to change the signed rule).**
  - If the two pilot-2 replicates each have about 1 600 completions with a 2.5 % SE, their relative difference has an SD of about 3.5 %.
  - A Normal approximation then gives P(diff > 5 %) of about 16 %, and P(diff > 3 %) of about 40 %.
  - So `CAPACITY_REPLICATES_DISAGREE` can fire by chance, and the 3 200 resize is likely.
  - The real SE is unknown until pilot 2 runs. It depends on the autocorrelation of the completion process at k = 16.
- An earlier version of the script pooled both runs into `estimate_mu`, with the SELECTION run labelled TRAIN. That output was discarded and the script re-run without it. No pooled or fitted value from SELECTION data is reported here.
