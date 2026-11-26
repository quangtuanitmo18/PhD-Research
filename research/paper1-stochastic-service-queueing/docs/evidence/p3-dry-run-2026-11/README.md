# Final P3 dry run on the built tree (2026-11-17) — evidence

No GPU, no network. Sources at `1b77c73` (`main`); shipped tree manifest
`52741e4b539b…6fdb33` (2.2.0, label-free); real tokenizers on the host (transformers 5.17.0).
Script: `run_p3_dry_run.py` (22 s). Result: **92 checks, all passed** (`report.json`).
Per-run digests of the request sequences and of the unit-rate arrival schedules, warm-up and
measurement, for the 244 run entries of the five campaigns: `schedule-digests.json`.
Counts and digests only; no prompt id or text.

| Campaign | Runs | Completions | Attempts | Stages |
|---|---|---|---|---|
| `nvidia-campaign-v4-pilot` | 26 | 17 500 | 19 250 | E1 8, CL-MIX1 6, CL-MIX1-3B 1, OPEN-DEV 6, OPEN-DEV-LONG 2, OPEN-DEV-NOSAMPLER 1, PILOT-E6 1, OPEN-DEV-3B 1 |
| `nvidia-campaign-v4-dev` | 43 | 60 000 | 66 000 | CL-MIX1 24, E1 4, OPEN-DEV 15 |
| `nvidia-campaign-v4-dev-3b` | 12 | 14 000 | 15 400 | CL-MIX1-3B 10, OPEN-DEV-3B 2 |
| `nvidia-campaign-v4-final` | 54 | 204 000 | 224 400 | E3 36, E5 12, E6 6 |
| `nvidia-campaign-v4-main` | 109 | 278 000 | 305 800 | the three above together |

DR-4 §1: 109 runs, at most 278 000 completions before §6, calibration 74 000 (= 60 000 +
14 000) and FINAL 204 000: all met. dev + dev-3b + final are exactly the runs of main, without
overlap.

| Check | Result |
|---|---|
| Contract 1.3.0, `prefix_cache = false` | all five configs |
| Each campaign rebuilt from the shipped slice as `init-campaign` does | reproduces the shipped label-free keys; every run has `attempt_budget` measurement rows; every open-loop run has a unit-rate schedule |
| Gamma streams (13: E6 × 6 in final, the same six in main, PILOT-E6), 100 000 draws each | mean within 1 % of 1 (0.9925–1.0051); SCV within 3 % of 2 (1.969–2.041); Kolmogorov–Smirnov against Gamma(½, 2): D between 0.0016 and 0.0040, below the 5 % critical value 0.0043 in all 13 |
| Tree rows of a Gamma run | are the first rows of its stream |
| Row reuse | E6 (6 + 6) and PILOT-E6: requests and warm-up of the source, own measurement arrivals; OPEN-DEV-NOSAMPLER: requests, warm-up and arrivals of its source |
| ±3-point mark check of the named CAP-CAL sources | passes with the first seed (11), no rejected source: dev 7B, dev-3b 3B, pilot 7B and 3B |
| E3 prefix property (36 runs) | halving the attempt budget leaves the first rows and the warm-up unchanged |

Choices made in the script, not signed: the Kolmogorov–Smirnov test of the Gamma(½) streams
(the signed test is for α = 1 only) with the 1 % level as the pass criterion because 13
streams are tested (all 13 also pass at 5 %); the schedule digests are of the unit-rate
increments, because the concrete offsets need λ̂_cap, which exists only after calibration on
the pod.

Not covered: anything that needs a GPU or an engine; concrete (λ-scaled) schedules.
