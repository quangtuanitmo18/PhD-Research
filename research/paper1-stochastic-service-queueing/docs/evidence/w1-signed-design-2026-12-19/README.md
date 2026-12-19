# W1 at the signed design, 10 world seeds (reviewer round 38 item 2), 2026-12-19

Synthetic rehearsal evidence only: world W1 (BIRTH_DEATH) from `worlds_v4`. It is not NVIDIA, MLX or main-campaign evidence. No GPU or billable action, no FINAL data of any real campaign, and no analysis-code change.

## 1. Verdict

- **Pre-set rule 2(c): CONTINUE.**
  - L1 p99 at 0.92 is FAIL in 0 of 10 runs (stop line ≥ 2).
  - L1 mean at loads ≤ 0.75 is FAIL in 0 of 10 runs at every load (stop line ≥ 2).
  - INCONCLUSIVE is counted separately, never as FAIL.
- **H1 key cell (L1, p99, 0.92):** PASS 7, INCONCLUSIVE 3, FAIL 0. All three INCONCLUSIVE cells are `STRADDLES_THRESHOLD`; `INSUFFICIENT_COMPLETIONS` does not appear at the signed design.
- **L1 mean at 0.92:** PASS 2, INCONCLUSIVE 7, FAIL 1 (seed 109: e = +0.150 [+0.107, +0.194]).
  - Mean e_bar over the 10 runs is +0.044 (SD 0.079). The Task 16 reference-design run had −0.200.
- **Correlation over the 10 runs** between (μ̂(16) − μ(16))/μ(16) and e_bar of L1 at 0.92: r = −0.76 (mean) and r = −0.79 (p99). An under-estimated μ̂(16) goes with L1 over-predicting at 0.92.
- **New fact:** in 1 of 10 seeds (103) W1 has an eligible kernel (gamma_rho 0.999 [0.989, 1.010]; weibull_rho the same). So "no eligible kernel on the birth-death world" (round 37 item 2(a)) holds for 9 of 10 seeds, not for all. That run froze M3, ran G5 and took 1.86 h.

## 2. Seeds, design, code

- **Seeds** were recorded at 2026-12-19 00:29:59 MSK, before any run (`SEEDS-RECORDED-BEFORE-RUN.txt`).
  - World seeds s = 101 … 110. For each s, `seeds_override[stage] = (1000 s + 1, …, 1000 s + 20)` for every stage of the three v4 configs: CL-MIX1, E1, OPEN-DEV, CL-MIX1-3B, OPEN-DEV-3B, E3, E5, E6.
  - `v4_tree._world_seed` maps these position by position onto each stage's ascending config seeds. So the run ids, the runs per cell, the seeds per load (6 at E3 0.20–0.75, 8 at 0.85/0.92) and the completion counts stay the signed config's. Only the world's random stream changes.
  - 101–110 do not overlap the μ̂ seed study's 1–30 (`docs/evidence/mu-check-seed-study-2026-12-18/`).
- **Design:** `s11_v4.design_sizes("signed")` = `{"*": None}` (config sizes); `wp5="gates"`.
- **Code:** commit `d7b8847` (branch `feature/paper1-main-campaign-code`). `analysis_code_hash` = `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c`. Python 3.12. `HOME` was a scratch directory, and each run's world tree was deleted after its numbers were written.

### Tools (SHA-256 in `tools/SHA256SUMS`)

| File | SHA-256 | Role |
|---|---|---|
| `w1_signed_run.py` | `bf62765f…` | One run. Calls `worlds_v4.make_reference_worlds()["W1"]`, `s11_v4.run_world(world, root, design="signed", wp5="gates")` and `worlds_v4.true_mu`. Its only intervention: for this process, `s11_v4.design_seeds` returns the seed override above (the original is still called, for validation). Writes numbers only. |
| `aggregate.py` | `9626d77c…` | Counts, rule 2(c), Pearson r, CSV tables. |
| `run_rest.sh` | `c7d60d64…` | First launcher for 102–110. Its 3-job limiter did not work in non-interactive zsh: all 9 started at once and free disk fell to 5.6 GiB. I killed my own runs 105–110 by PID 25 s after start and deleted their partial trees; they wrote no result. |
| `run_one.sh` | `e054be08…` | Reruns 105–110 two at a time (`xargs -P 2`). Refuses to start a run below 7 GB free. |

Commands (cwd = `research/paper1-stochastic-service-queueing`):

```
HOME=<scratch>/home python -I -B tools/w1_signed_run.py . 101 <out>      # timing run, alone
tools/run_rest.sh                                                        # 102-104 completed (105-110 killed, see above)
printf "%s\n" 105 106 107 108 109 110 | xargs -P 2 -I{} tools/run_one.sh {}
python -I -B tools/aggregate.py <out> outputs
```

## 3. Results (item 2(a)–(c))

Full per-run tables:
- `outputs/per-run-cells.csv`: L1 and L1-const × mean/p95/p99/P_d0 × 6 loads, with e_bar, CI, verdict, n_runs and flags.
- `outputs/mu-hat.csv`: μ̂(c), true μ(c), relative error, rel_se and completions, c = 1…16.
- `outputs/runs/*.json`: the raw per-run numbers.

`outputs/tables.md` (counts over 10 runs):

| Cell | PASS | INCONCLUSIVE | FAIL |
|---|---|---|---|
| H1 key cell L1 p99 0.92 | 7 | 3 | 0 |
| L1 mean 0.20 | 10 | 0 | 0 |
| L1 mean 0.40 | 9 | 1 | 0 |
| L1 mean 0.60 | 10 | 0 | 0 |
| L1 mean 0.75 | 10 | 0 | 0 |
| L1 mean 0.85 | 10 | 0 | 0 |
| L1 mean 0.92 | 2 | 7 | 1 |
| L1-const mean 0.20 | 0 | 0 | 10 |
| L1-const mean 0.40 | 0 | 1 | 9 |
| L1-const mean 0.60 | 0 | 0 | 10 |
| L1-const mean 0.75 | 0 | 4 | 6 |
| L1-const mean 0.85 | 0 | 9 | 1 |
| L1-const mean 0.92 | 0 | 10 | 0 |

| seed | μ̂(16) rel err % | L1 mean 0.92 e_bar [CI] verdict | L1 p99 0.92 e_bar [CI] verdict |
|---|---|---|---|
| 101 | −0.01 | +0.040 [−0.088, +0.168] INCONCLUSIVE | +0.021 [−0.119, +0.161] PASS |
| 102 | +0.10 | −0.066 [−0.164, +0.032] INCONCLUSIVE | −0.049 [−0.143, +0.045] PASS |
| 103 | +0.18 | −0.018 [−0.093, +0.056] PASS | −0.014 [−0.079, +0.050] PASS |
| 104 | −1.61 | +0.166 [−0.024, +0.356] INCONCLUSIVE | +0.158 [−0.025, +0.341] INCONCLUSIVE |
| 105 | −0.48 | +0.123 [+0.006, +0.240] INCONCLUSIVE | +0.070 [−0.028, +0.168] PASS |
| 106 | −0.32 | +0.001 [−0.096, +0.097] PASS | +0.004 [−0.092, +0.100] PASS |
| 107 | −0.73 | +0.013 [−0.090, +0.117] INCONCLUSIVE | −0.001 [−0.123, +0.121] PASS |
| 108 | +0.07 | −0.027 [−0.145, +0.092] INCONCLUSIVE | −0.056 [−0.213, +0.101] INCONCLUSIVE |
| 109 | −0.79 | +0.150 [+0.107, +0.194] FAIL | +0.146 [+0.076, +0.215] INCONCLUSIVE |
| 110 | −1.26 | +0.062 [−0.046, +0.170] INCONCLUSIVE | +0.054 [−0.042, +0.151] PASS |

**Flags of the L1 INCONCLUSIVE cells:**
- At 0.92, every one is `STRADDLES_THRESHOLD`: mean 7, p95 7, p99 3, P_d0 6.
- The few at lower loads (0.20 p95, 0.40 mean and P_d0, 0.75 p99; one run each) carry `MC_ERROR_NOT_NEGLIGIBLE` with the interval inside the threshold.

**μ̂ at the CL levels** (10 runs, relative error %):

| c | mean | SD | min | max | runs with \|e\| ≥ 3 % | rel_se |
|---|---|---|---|---|---|---|
| 1 | −0.65 | 1.46 | −3.48 | +1.34 | 1 | 2.08–2.10 % |
| 2 | −0.88 | 2.27 | −4.72 | +2.48 | 2 | 1.92–1.96 % |
| 4 | −0.24 | 2.13 | −4.77 | +1.85 | 1 | 1.80–1.83 % |
| 8 | +1.00 | 2.32 | −2.78 | +5.34 | 2 | 1.91–1.94 % |
| 12 | −0.69 | 1.88 | −2.93 | +2.39 | 0 | 1.99–2.04 % |
| 16 | −0.49 | 0.61 | −1.61 | +0.18 | 0 | 0.65–0.66 % |

At 0.92, over the 10 runs:

| Model | mean e_bar | SD | p99 e_bar | SD |
|---|---|---|---|---|
| L1 | +0.044 | 0.079 | +0.033 | 0.074 |
| L1-const | +0.097 | 0.087 | +0.054 | 0.076 |

## 4. Item 2(e): measurement-side shift at 0.92 (report only)

**The fixture design** (`tests/analysis/fixtures/v4_reference/runs_errors.json`):
- 6 replications per load (seeds 11, 29, 47, 1001, 1002, 1003).
- Run length **10 000 requests at 0.75 and 0.92**, 2 000 at the other loads.
- `summary.json` `n_reps` = 200 is the prediction Monte-Carlo count.

**The chain's reference design** (`s11_v4.design_sizes("reference")`) runs **2 000 requests per E3 run at every load**, with 8 runs at 0.85/0.92.

e_bar at 0.92 (chain from `docs/evidence/s11-frozen-chain-2026-12/outputs/<W>/chain/evaluate/final-evaluation-v4.json`, errors_by_run):

| World | Model | Metric | chain, 8 runs | chain, first 6 runs | chain per-run SD | fixture, 6 runs | fixture per-run SD |
|---|---|---|---|---|---|---|---|
| W1 | L1 | mean | −0.200 | −0.156 | 0.116 | −0.023 | 0.034 |
| W1 | L1 | p99 | −0.111 | −0.074 | 0.102 | −0.009 | 0.038 |
| W1 | L1-const | mean | −0.157 | −0.107 | 0.126 | +0.007 | 0.036 |
| W1 | L1-const | p99 | −0.079 | −0.039 | 0.105 | +0.010 | 0.038 |
| W3 | L1 | mean | −0.089 | −0.045 | 0.184 | +0.063 | 0.062 |
| W3 | L1 | p99 | +0.141 | +0.193 | 0.210 | +0.302 | 0.078 |
| W3 | L1-const | mean | −0.031 | +0.024 | 0.211 | +0.129 | 0.057 |
| W3 | L1-const | p99 | +0.182 | +0.241 | 0.230 | +0.342 | 0.074 |
| W3 | M3-oracle | mean | −0.201 | −0.171 | 0.109 | −0.099 | 0.012 |
| W3 | M3-oracle | p99 | −0.125 | −0.102 | 0.090 | −0.083 | 0.020 |

**Reading** (inferred, not tested beyond what is shown):
- The reference-design chain runs at 0.92 are 5× shorter than the fixture's. Their per-run SD is 3–9× larger, and every model shifts the same way, by 0.04–0.18 below the fixture.
- At the signed design (10 333 per run at 0.92), the 10-seed mean of W1 L1 mean is +0.044 (SD 0.079) and of p99 +0.033, close to the fixture's −0.023 / −0.009.
- So the Task 16 W1 numbers at 0.92 (−0.200 / −0.111) belong to the short reference-design runs, not to the frozen chain at the signed design.
- Within the signed design, the remaining spread follows μ̂(16) (r ≈ −0.8).

## 5. Runtime and not verified

**Runtime.**
- One run without an eligible kernel: 835–955 s (fit-dev 189–229 s, evaluate 612–667 s); peak RSS 5.4 GB.
- Seed 103, with an eligible kernel: 6 685 s (freeze/G5 3 080 s, evaluate 2 791 s). It ran beside the brief over-launch and beside 102/104.
- Total: 4.04 machine hours for the 10 runs.
- CPU was shared with other agents throughout, so times are upper estimates. The timing run (seed 101, 842 s) is in `outputs/timing-2d.md`.

**Not verified.**
- Any real-data behaviour.
- The cause of the high-load shift, beyond the run-length difference shown in §4.
- G5 and M3 results of seed 103 (not extracted; only the L1/L1-const cells asked for).
- W3 at the signed design (not run).

## Addendum 2026-12-19 (reviewer round 39 item 2; appended, earlier text unchanged)

Item 2 accepted; rule 2 (c) gives CONTINUE; the W1 block of round 38 is lifted.

**(a) H1 status per run (`h1_v4`, field `H1.status` of `outputs/runs/w1-signed-<seed>.json`), counted 2026-12-19:**

| status | runs | seeds |
|---|---|---|
| REJECTED | 7 | 101, 102, 103, 105, 106, 107, 110 |
| UNDECIDED | 3 | 104, 108, 109 |
| HOLDS | 0 | — |

HOLDS = 0/10, as the reviewer expected from the code (HOLDS only when p99 at 0.92 FAILs and every mean ≤ 0.75 PASSes).
The three UNDECIDED runs have p99 at 0.92 INCONCLUSIVE; seed 109 also has mean at 0.40 INCONCLUSIVE.

**(b) Limitations.** 0/10 only bounds the false-confirmation rate from above (about 26 % at 95 % confidence: 1 − 0.05^(1/10)
= 0.259). L1 mean at 0.92 is INCONCLUSIVE 7/10 and FAIL 1/10 in a world where L1 is true, so the paper does not interpret
that cell. W2 and W3 have not been run at the signed design; the evidence on the power of H1 is one WP run.

**(c) Seed 103.** The chain output tree of this run was deleted after the run (disk), so its M3 verdicts and its G5 result
cannot be extracted; it was not rerun (ruling). What remains in `outputs/runs/w1-signed-103.json`: `eligible_kernel` true
(gamma_rho 0.999 [0.989; 1.010]; gamma 1.018 [1.000; 1.037] not eligible), status OK, steps fit-dev, wp5-attest G3/G6/G7,
wp5-gates, wp5-contract, freeze (3 080 s), fit-dev 3B, freeze-3b, evaluate (2 791 s). Record: **1/10 runs, the
mean-preservation gate passed M3 in a world where L1 is true.** Not blocking.
