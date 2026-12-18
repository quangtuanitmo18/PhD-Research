# μ̂ seed study for the W1 mu_check FAIL (reviewer round 37 item 2(b)), 2026-12-18

Synthetic rehearsal worlds only. This is engineering evidence: no NVIDIA data, no FINAL data, no pod.

## Verdict: STOP. The 2-SE stop rule fired.

The rule: stop if |mean relative error| > 2 × SE of the mean (SD/√n) at any c.

- **W1, 30 seeds.** At c = 4 (a CL level) the mean is −0.57 % and the SE of the mean is 0.27 %, so |mean| = 2.16 SE of the mean.
  - The raw D₄/τ₄ gives the same −0.57 %. PAVA did not change c = 4 in any seed, so isotonic pooling does not cause this.
- **W3, 8 seeds.** c = 7 is at 2.04 SE of the mean and c = 15 at 2.42. Both are non-CL levels.

As instructed, I did not write "sample-size noise of the reference design". I stopped and am reporting. This is a question about the estimator, and the reviewer decides it.

Context for the reviewer. These are facts from the tables below, not a conclusion:

- **Multiplicity.** The rule is applied at 16 levels in each of 2 worlds, so 32 tests. Under "no bias", about 1.5 of 32 would exceed 2 SE by chance. With t₂₉ (critical value 2.045), W1 c = 4 still exceeds.
- **W1 and W3 have the same true μ(c).** At c = 4, W3's mean has the opposite sign (+0.21 % ± 0.50 %).
- **All |mean| values are small.** The largest at a CL level is 0.57 %, well below the 3 % limit.
- **The 3-SE test never failed at a CL level.** In W1 it failed once in 480 seed-levels (c = 9).
- **The Task 16 run is an outlier.** Its W1 realisation ("config" seeds, no override) has c = 16 at +3.89 %. All 30 override seeds lie between −1.79 % and +2.43 % (SD 1.13 %), so +3.89 % is about 3.2 SD above the 30-seed mean.
  - The same config seeds at the signed design also give c = 16 at +2.31 %, which is 3.5 Wald SE.
  - At the signed design the K16 TRAIN streams are drawn from the same run-id seeds as at the reference design, so the two runs are not independent.
  - I did not look into why the config-seeded tree is high at c = 16. That would need W1 at the signed design with several override seeds, at about 6.5 min per run.

## What was run

- **Code.** Commit `e23b37e` when the study started; HEAD moved to `b787406` during it, a commit by another session.
  - `analysis_code_hash()` = `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c` before and after.
  - No file under `analysis/` or `src/` was changed. Nothing in `REQUIRED_ANALYSIS_SOURCE_FILES` was touched.
- **Tool.** `mu_seed_run.py`, which only calls existing functions:
  - `v4_tree.write_world_tree` builds the 7B DEV tree (`configs/nvidia-campaign-v4-dev.toml`) at the sizes from `s11_v4.design_sizes(design)`;
  - `s11_v4._pv4(["fit-dev", …, "--model-id", "main7b", "--rehearsal"])` runs `pipeline_v4.main` exactly as step 2 of `run_world` does.
  - Only fit-dev is run: no freeze, no evaluate, no FINAL tree. Each tree is deleted after its fit.
  - `HOME` was a scratch home (`scratchpad/r37mu/home`), so the real `~/paper1-results` was not touched.
- **Seeds.** Every DEV run gets a new world stream, `derive_seed(world, "v4-tree", stage, cell_id, 1000·s + j)`.
  - Study seed `s` sets `seeds_override = {"CL-MIX1": (1000s+1 … 1000s+4), "E1": (1000s+1,), "OPEN-DEV": (1000s+1 … 1000s+5)}`.
  - `config` means no override: run-id seeds, the same as Task 16's `run_world`.
  - W1: s = 1 … 30, plus config. W3: s = 1 … 8, plus config. W1 and WP at the signed design: config only.
- **Commands.** Run from `P` = `research/paper1-stochastic-service-queueing`:

  ```
  HOME=<scratch>/home PYTHONPATH=src:. PYTHONDONTWRITEBYTECODE=1 <main .venv>/bin/python -B \
    docs/evidence/mu-check-seed-study-2026-12-18/mu_seed_run.py $P <W1|W3|WP> <config|s> <scratch>/out [reference|signed]
  run_all.sh            # jobs.txt through xargs -P 4
  python3 aggregate.py <scratch>/out docs/evidence/mu-check-seed-study-2026-12-18
  ```

- **Wall time.**
  - W1 config alone: 12:50:33–12:53:41 (188 s).
  - Batch: 12:54:05–13:58:36 (64.5 min) for 42 jobs at 4 in parallel, sharing the machine with S11 and pytest (load average 11–23). The batch log is in `runner.log`.
  - Fit times, which depend on machine load: W1 fit-dev 181–1 158 s; W3 311–448 s; W1 signed 386 s; WP signed 2 037 s. The fit times of all 42 runs sum to 15 129 s.
  - `ruff check` reports only RUF100 (unused `# noqa: E402`) on `mu_seed_run.py`. I left it as run, so that the hash matches the executed file.
- **The SE that the fit records.** The field is `mu_hat.estimate.levels[c].rel_se`. Two places define it:
  - `analysis/main/service_rate.py:217` declares it as `1 / sqrt(D_c), None when D_c = 0`;
  - `analysis/main/service_rate.py:307` computes it.

  It is a relative Wald SE of the raw D_c/τ_c. It ignores serial dependence, and it is not recomputed for the isotonic or interpolated value. No absolute SE is recorded. The 3-SE test below uses SE = `used × rel_se`. That is the mapping Task 16's `compare.py` used, and `s11_v4.mu_check` applies it unchanged.

## Tables

e = (μ̂(c) − μ(c)) / μ(c), where μ̂ = `levels[c].used`.

Column guide:
- **sem**: SD/√n.
- **rel_se**: mean of the recorded `rel_se`.
- **>3SE**: share of seeds with |μ̂ − μ| > 3·used·rel_se.
- **≥3 %**: share of seeds with |e| ≥ 3 %. The 3 % rule applies only at the CL levels 1, 2, 4, 8, 12, 16.

### W1, reference design, n = 30

`s11_v4.mu_check` FAILs in 13 of 30 seeds. Every failure comes from the 3 % rule at a CL level, except one seed that fails the 3-SE test at c = 9. Failing levels: c = 12 in 4 seeds alone; (2, 8) in 2; and once each 1, (1, 12), 2, (2, 12), (4, 12), 8 and 9.

| c | mean e | SD e | sem | mean/sem | rel_se | >3SE | ≥3 % |
|---|---|---|---|---|---|---|---|
| 1 CL | −0.34 % | 1.61 % | 0.29 % | −1.15 | 1.49 % | 0 | 0.07 |
| 2 CL | +0.22 % | 2.15 % | 0.39 % | 0.56 | 1.80 % | 0 | 0.13 |
| 3 | +0.51 % | 2.53 % | 0.46 % | 1.11 | 2.63 % | 0 | 0.23 |
| **4 CL** | **−0.57 %** | 1.45 % | 0.27 % | **−2.16** | 1.71 % | 0 | 0.03 |
| 5 | −0.85 % | 2.51 % | 0.46 % | −1.85 | 2.80 % | 0 | 0.17 |
| 6 | +0.08 % | 3.29 % | 0.60 % | 0.13 | 3.05 % | 0 | 0.43 |
| 7 | +0.30 % | 3.25 % | 0.59 % | 0.51 | 3.30 % | 0 | 0.27 |
| 8 CL | +0.39 % | 1.72 % | 0.31 % | 1.25 | 1.92 % | 0 | 0.10 |
| 9 | −0.13 % | 3.43 % | 0.63 % | −0.20 | 3.87 % | 0.03 | 0.33 |
| 10 | +0.44 % | 2.99 % | 0.55 % | 0.80 | 3.99 % | 0 | 0.27 |
| 11 | −0.19 % | 3.50 % | 0.64 % | −0.30 | 3.95 % | 0 | 0.37 |
| 12 CL | +0.15 % | 2.24 % | 0.41 % | 0.36 | 1.99 % | 0 | 0.23 |
| 13 | −0.21 % | 3.30 % | 0.60 % | −0.35 | 4.31 % | 0 | 0.43 |
| 14 | −0.60 % | 4.04 % | 0.74 % | −0.82 | 4.47 % | 0 | 0.53 |
| 15 | +0.97 % | 3.21 % | 0.59 % | 1.65 | 4.52 % | 0 | 0.47 |
| 16 CL | +0.28 % | 1.13 % | 0.21 % | 1.37 | 1.34 % | 0 | 0.00 |

### W3, reference design, n = 8

`mu_check` FAILs in 2 of 8 seeds.

| c | mean e | SD e | sem | mean/sem | rel_se | >3SE | ≥3 % |
|---|---|---|---|---|---|---|---|
| 1 CL | +0.56 % | 1.45 % | 0.51 % | 1.09 | 1.49 % | 0 | 0.00 |
| 2 CL | +0.89 % | 1.57 % | 0.55 % | 1.61 | 1.80 % | 0 | 0.12 |
| 3 | −1.00 % | 3.72 % | 1.31 % | −0.76 | 2.64 % | 0 | 0.50 |
| 4 CL | +0.21 % | 1.40 % | 0.50 % | 0.43 | 1.71 % | 0 | 0.00 |
| 5 | +0.61 % | 3.25 % | 1.15 % | 0.53 | 2.78 % | 0 | 0.25 |
| 6 | −0.45 % | 3.36 % | 1.19 % | −0.38 | 3.05 % | 0 | 0.38 |
| **7** | **+1.60 %** | 2.22 % | 0.78 % | **2.04** | 3.28 % | 0 | 0.38 |
| 8 CL | −0.46 % | 2.28 % | 0.81 % | −0.57 | 1.92 % | 0 | 0.12 |
| 9 | −0.19 % | 3.53 % | 1.25 % | −0.15 | 3.84 % | 0 | 0.50 |
| 10 | +1.58 % | 4.15 % | 1.47 % | 1.08 | 3.98 % | 0 | 0.38 |
| 11 | +2.83 % | 4.02 % | 1.42 % | 1.99 | 3.97 % | 0 | 0.62 |
| 12 CL | +0.37 % | 1.05 % | 0.37 % | 0.99 | 2.00 % | 0 | 0.00 |
| 13 | −0.82 % | 4.40 % | 1.56 % | −0.52 | 4.31 % | 0 | 0.62 |
| 14 | −0.17 % | 2.84 % | 1.00 % | −0.17 | 4.47 % | 0 | 0.25 |
| **15** | **+1.94 %** | 2.26 % | 0.80 % | **2.42** | 4.50 % | 0 | 0.38 |
| 16 CL | +0.46 % | 0.79 % | 0.28 % | 1.67 | 1.34 % | 0 | 0.00 |

### Config-seed runs (single realisations)

| run | c = 1 | c = 4 | c = 16 | rel_se(16) | D₁₆ | mu_check |
|---|---|---|---|---|---|---|
| W1 reference (= Task 16) | +1.61 % | −3.02 % | +3.89 % | 1.44 % | 4 855 | FAIL [4, 16] |
| W1 signed | +6.62 % | −3.12 % | +2.31 % | 0.67 % | 22 430 | FAIL [1, 4, 16] |
| W3 reference (= Task 16) | −0.55 % | −1.51 % | −0.10 % | 1.38 % | 5 216 | PASS |
| WP signed | +1.28 % | −0.15 % | −0.31 % | 0.65 % | 23 807 | PASS |

The W1 reference row reproduces Task 16's 3.02 % and 3.89 % exactly. That shows the driver and Task 16's `run_world` give the same fit.

## SE of μ̂(16) at the signed design

This was asked for the "otherwise" branch. I measured it before the stop rule fired, so it is given here for information. Two runs measured it directly at the signed design, `design_sizes("signed")`, with K16 TRAIN at 2 × 10 000:

- **WP:** `rel_se` = 0.648 %, D₁₆ = 23 807.
- **W1:** `rel_se` = 0.668 %, D₁₆ = 22 430.

At the reference design the empirical SD of e(16) was below the recorded `rel_se`:
- W1: 1.13 % against 1.34 %, a ratio of 0.84;
- W3: 0.79 % against 1.34 %, a ratio of 0.59.

If the same ratios held at the signed design, the true SE of μ̂(16) there would be about 0.4–0.55 %. That is inferred, not measured. Measuring it needs signed-design seed runs; none were run.

The sample-size record (§S5) assumed 16 000 completions, which gives 0.79 %. Both worlds give more completions than that.

The signed design does not tighten c = 1 … 12. `rel_se` there stays at 1.8–2.1 %, and at c = 1 it gets wider than at the reference design, because K01 is 1 000 per run instead of 2 000. So in these worlds the 3 % rule at CL levels below 16 will keep failing in a sizeable share of runs.

## Files

| file | SHA-256 |
|---|---|
| `mu_seed_run.py` | `631eabc8a1bf18a55d7f698c234b26889f3bd19cad4ea44025f90ef85f9acc53` |
| `aggregate.py` | `6f167ad3b9882353d97efbea73a1d126b4a923897a28fa4540b740190f202e5e` |
| `run_all.sh` | `d848c9eae1957225fb9fafe6d08e20683792c647f54597362781e69731209b52` |
| `jobs.txt` | `cc40815d4ca4893a5108aee5a45e5b07a82a0a3256db003511a6db3c866645bc` |
| `per_seed.csv` (one row per run × c; numbers only) | `43fe73e6a6cce245710cdf8bcf67b04c67361dd4660ed1fc0c65e7c657be985c` |
| `summary.json` | `add8de8edf0873ae1dc3acb2ca176aad42b78de3f764beeafe61ec6452ee6341` |

Note: the W1 config run (12:50) used the version of `mu_seed_run.py` before the WP option was added. Only the world line and the usage text differ; the hash above is of the version used for all other runs.

---

## Addendum 2026-12-19 (reviewer round 38, item 3)

### Ruling recorded

The reviewer accepted the study. There is no evidence of a meaningful bias:
- In W1 over 30 seeds, |mean bias| at the CL levels is at most 0.6 %, and its sign is not consistent.
- The round-37 2-SE rule did not correct for the number of levels tested; the reviewer called this their own error.

**Verdict, replacing the STOP above: sample-size noise of the reference design.** The earlier text is kept unchanged.

### Item 3(a): how the Task 16 run differs from the 30 study seeds

**Code** at the start of this addendum: HEAD `efb6efa`.
- `analysis_code_hash()` = `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c` before and after.
- No analysis code was changed.
- HOME was a scratch home, at most 2 processes ran, and no FINAL tree was built.

**What is the same.** I checked this in the code and confirmed it by the per-run decomposition below.

- **Same runs and same pooling.** Both use the same 7B DEV config and the same reference-design sizes (`s11_v4.design_sizes("reference")`):
  - K01 2 × 2 000, other CL k 2 × 1 000, OPEN-DEV 2 × 2 000 per load.
  - The same 20 TRAIN runs enter μ̂: 12 CL-MIX1 (K01–K16, seeds 11 and 29) and 8 OPEN-DEV (RHO020/040/075/092, seeds 11 and 29).
  - The pooling is the same: `diagnostics_v4.mu_hat_section`, the stages `MU_STAGES = ("CL-MIX1", "OPEN-DEV")`, D_c and τ_c summed over the runs.
  - E1 and SELECTION runs do not enter the pool in either case.
  - The override changes no stage, no run, no size, and nothing about which runs are pooled.
- **Same arrival times.** Every open run's arrivals are the frozen schedule `freeze.concrete_schedules[run_id]`, built from `_unit_offsets(plan)` = `unit_increments(plan.run_id, …)`. That depends only on the run id. So all 301 realisations (config plus seeds 1–300) have identical OPEN-DEV arrival times.

**The only difference is the world seed of each run** (`v4_tree._world_seed`), which feeds the request draw and the service RNG `world.simulate(…, seed)`:
- config: `derive_seed("W1", "v4-tree", campaign_id, run_id)`;
- study seed s: `derive_seed("W1", "v4-tree", stage, cell_id, 1000·s + j)`.

In the birth–death world W1, a request's content does not affect its service, so only the service-time draws differ.

### Rerun of the exact config in the seed-study harness

`mu_seed_run.py W1 config`, run twice in parallel (00:30:01–00:32:14, about 132 s each). Results are in `rerun-config-1.json` and `rerun-config-2.json`.
- Every level's `used`, `rel_se` and `completions` is identical to the round-37 config run and to Task 16: c = 4 −3.0234 %, c = 16 +3.8879 %, D₁₆ = 4 855.
- The run is deterministic. Only the timing fields differ, which is why the file hashes differ.

### Per-run decomposition

`mu_decompose.py` builds the same DEV tree without fit-dev. It sums `occupancy_counts` per TRAIN run, as `mu_hat_section` does, and calls `pipeline_v4._mu_hat_of_model` for the pooled value.
- For config and seeds 1–30, the pooled D_c and raw D_c/τ_c at c = 4 and 16 match the fitted runs exactly (0 mismatches).
- I then extended it to seeds 31–300, about 7 s per seed: 00:35:06–00:53:59, 2 processes.
- The relative error below is of the raw D_c/τ_c. At c = 4 and c = 16 that equals `used` in every fitted run.

Config against 300 study seeds (`decomp_summary.json`, `decomp_per_seed.csv`):

| quantity | config | seeds mean | seeds SD | z | seeds at least as extreme (of 300) |
|---|---|---|---|---|---|
| e₁₆ pooled | **+3.89 %** | +0.14 % | 1.30 % | +2.88 | **2** (max +4.15 %) |
| D₁₆ pooled | 4 855 | 5 580 | 234 | −3.10 | 0 (min 5 046) |
| e₁₆, CL-MIX1 runs only | +0.84 % | +0.31 % | 2.36 % | +0.22 | 128 |
| e₁₆, OPEN-DEV runs only | **+5.99 %** | +0.11 % | 1.62 % | +3.64 | **0** (max +5.28 %) |
| D₁₆, OPEN-DEV runs only | 2 933 | 3 655 | 234 | −3.09 | 0 (min 3 112) |
| e₄ pooled | −3.02 % | +0.00 % | 1.79 % | −1.69 | 12 |

- The excess at c = 16 comes entirely from the OPEN-DEV runs. Per run, all four high-load runs are high in the config draw (z against seeds 1–30):
  - RHO092 seed 11: z of the rate +2.94;
  - RHO092 seed 29: +1.72;
  - RHO075 seeds 11 and 29: +1.36 and +1.06.
- The two K16 closed runs are ordinary: z of the rate +0.33 and −0.53 (also against seeds 1–30).
- **Low D₁₆ and a high rate go together.** With arrivals fixed, faster services empty the system out of c = 16 sooner, so fewer completions are recorded there. Across the seeds, the correlation of D₁₆ with the c = 16 rate is −0.71 for the RHO092 runs and −0.50 for RHO075.
- c = 4 (−3.02 %) is ordinary: 12 of 300 seeds are at least as low. It comes from the K04 closed runs (rate z −1.05 and −1.30, against seeds 1–30).
- **The bias question.** Over 300 seeds the mean raw error is +0.00 % at c = 4 (SE of the mean 0.10 %) and +0.14 % at c = 16 (SE of the mean 0.075 %). The −0.57 % at c = 4 over 30 seeds does not persist.

### Reading

- The +3.89 % reproduces exactly.
- It is a tail draw of the service RNG, not a different configuration:
  - the pooled value has 2 of 300 study seeds as high (about the 99.3rd percentile);
  - the OPEN-DEV part is beyond all 300 study seeds.
- I found no mechanism that would make the config seed path differ systematically. The seed formula is the only difference, and both formulas are SHA-256 based.
- With a single config realisation, a systematic difference cannot be excluded from the data alone.
- Note: the 30-seed SD of e₁₆ (1.13 %) understated the 300-seed SD (1.30 %). The 3.2 SD figure in round 38 becomes 2.9 SD.

**Caveat on what the study measures.** The study seeds vary only the service-time noise. The OPEN-DEV arrival schedule is frozen by run id and is the same in every realisation. So the SDs above exclude arrival-schedule variability.

### Files added

| file | SHA-256 |
|---|---|
| `mu_decompose.py` | `ff9c81332a45972fb38419efb0d85b4e46847a1cb27a4ca1bbafbd0280b50bd4` |
| `decomp_summary.py` | `3b9f9c5e34b06d8e3bd38a91d77e8d8430d2f619f712007957a1a48bef2c5c22` |
| `decomp_per_seed.csv` (config + seeds 1–300; numbers only) | `43888034b1b9f034072dbd6cdcefdb748a3f050d2c08c46323e25ad734621223` |
| `decomp_summary.json` | `93d5d78393bc604eebb9bb93eeb8daebe399afecbee510de71b16902438c04f5` |
| `rerun-config-1.json` | `1df464af514bf304d8e74464baca07c8a11d91b27837d95bf4d7facb14c4b363` |
| `rerun-config-2.json` | `3f265041c10702b34880eeeb8256a5d0e4c66a2312d0ce807a7f73008ba11ad3` |

Commands, run from P with `HOME=<scratch>/home PYTHONPATH=src:. PYTHONDONTWRITEBYTECODE=1`:
- the two reruns: `<venv python> -B …/mu_seed_run.py $P W1 config <out>`, each with its own HOME;
- the decomposition: `seq 1 300 | xargs -P 2 -I{} <venv python> -B …/mu_decompose.py $P {} <out>`, plus `mu_decompose.py $P config <out>`;
- the summary: `python3 decomp_summary.py <out> <this folder>`.
