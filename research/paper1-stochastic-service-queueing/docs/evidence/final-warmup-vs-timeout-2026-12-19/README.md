# FINAL, replacement and top-up: expected warm-up (pilot-2 prior) vs the nominal warm-up timeout (reviewer round 40 A.4 (a)), 2026-12-19

Engineering arithmetic on the Mac. No measurement, no GPU, no change to `src/`, `analysis/` or `tests/`.

## Verdict
**No cell has nominal timeout / expected warm-up < 1.5.** Every campaign passes:
- **FINAL:** minimum ratio **5.49** at `main7b/E3/RHO020`: expected 655.6 s against the nominal 3 600 s.
- **Replacement:** minimum ratio 10.98 at `main7b/OPEN-DEV/RHO040`.
- **Top-up:** minimum ratio **2.31** at `main7b/CL-MIX1/K01`, `K02`, `K08` and `K12`: expected 1 559.7 s.

So running these three campaigns without `--timing-prior` (nominal timeout 3 600 s; round 40 A.4 (a)) leaves at least a 2.3 × margin over the warm-up time that the prior-path code expects.

## How the expected warm-up is derived (read from code at `29972dc`)
- **Nominal timeout.** `[limits] warmup_timeout_s = 3600` in:
  - `configs/nvidia-campaign-v4-final.toml:67`
  - `configs/nvidia-campaign-v4-dev-replacement.toml:61`
  - `configs/nvidia-campaign-v4-dev-topup.toml:61`

  The contract default is also 3 600 (`src/paper1/nvidia_contract.py:328`). Without a prior, freeze keeps this value: `NO_TIMING_PRIOR`, `src/paper1/nvidia_commands.py:8805`.
- **Timeout with the prior.** It would be `max(nominal, ceil(2 × expected))` (`src/paper1/nvidia_feasibility.py:173`; module docstring `:3-16`).
- **Expected warm-up.** `compute_warmup_timeouts` (`nvidia_feasibility.py:187-280`) is the same call freeze makes with `--timing-prior` (`nvidia_commands.py:8574-8579`). Its three sources:
  - `PRIOR_SAME_CELL`: `warmup_min × t̂ / c` (`:253`).
  - `OPEN_LOOP_SCHEDULE`: `warmup_min / (ρ × λ̂_cap)` (`:259-263`; rate from `plan_cell_warmup`, `src/paper1/nvidia_campaign.py:348-352`).
  - `PRIOR_STAGE_BOUND`: `warmup_min × bound(c)` (`:274`).
- **Inputs.**
  - `warmup_min` = 200 (config `[limits] warmup_min_completions`).
  - The prior is `tests/data/pilot2-timing-prior.json`, SHA-256 `e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7`. Its gpu_name is `NVIDIA A100-SXM4-80GB`.
  - λ̂_cap comes from the pilot-2 `estimate.json`: `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/estimate.json`, SHA-256 `6e94ecda89b632c44aa05d75df887ae66b436f43d5d3a8b17ab1366306d474ad`. Values: main7b 1.52541 rps, external3b 2.42281 rps. This is the same input as `docs/evidence/qualify-host-noise-and-eta-2026-12-17/wd_runs.py`.

**Note.** Every FINAL and replacement cell is open-loop. For them the expected warm-up comes from the arrival schedule and λ̂_cap, **not** from the prior's latencies. Only the top-up's CL-MIX1 cells use the prior's latencies.

## Files
- `final_warmup_vs_timeout.py`: the computation. It only calls existing functions.
- `output.txt`: per cell, the source, the maximum expected warm-up, the nominal timeout and the ratio.
- `output.json`: the same data plus the worst cell per campaign.
- `SHA256SUMS`: checksums of these files.

Command (cwd `research/paper1-stochastic-service-queueing`, main `.venv` Python 3.12):

```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -B docs/evidence/final-warmup-vs-timeout-2026-12-19/final_warmup_vs_timeout.py \
  ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/estimate.json tests/data/pilot2-timing-prior.json \
  docs/evidence/final-warmup-vs-timeout-2026-12-19/output.json configs/nvidia-campaign-v4-final.toml \
  configs/nvidia-campaign-v4-dev-replacement.toml configs/nvidia-campaign-v4-dev-topup.toml
```

## Not verified
- These are the A100 λ̂ values of pilot 2, not those of the main rental. The real λ̂ comes from the DEV `estimate`. A real λ̂ lower than pilot 2's raises the open-loop expectation in proportion: E3 RHO020 would reach a ratio of 1.5 only at λ̂ ≈ 0.42 rps for main7b.
- The top-up config lists every cell. A real top-up runs only the named cells.
