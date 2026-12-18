# Round 36 B — Plan D Task 16: report (2026-12-18)

## Verdict

STOPPED. Nothing committed. The S11 runs were timed but not run at full size, for three reasons:

1. **The full suite has 3 failures that are not baseline failures.** All three are in
   `tests/test_slow_test_policy.py`. The cause is a test-only commit, `dd90185`, not the
   production code. Under the brief I stop on this and do not fix it.
2. **S11 as Task 16 writes it cannot run W1 to the end.** At the reference design no 7B kernel is
   eligible in W1, so the synthetic-mode `run_world` refuses at the 3B fit. Separately, W1's μ̂
   check fails.
3. **The projected S11 time is more than 10 h of sequential compute.** WP's `freeze` step alone ran
   for more than 5 h; I stopped it.

What did hold:

- The analysis code hash is `178c6d01…`, unchanged since `b849cf9`.
- release.json is still `67d562f3…` and verifies clean (104 files). Task 16 changed no release file.
- Both planning probabilities are 1.00, above the 0.8 stop line.

## 1. Full suite

Where it ran: the G1 worktree, moved with `git checkout --detach` from `dd90185` to `bdacd38`
(tracked files were clean). The copied untracked trees were in place: `.venv-mlx` 473M,
`data/interim` 242M, `release-assets-v1/workloads` 219M.

Environment:
- `T3_HARNESS_VENV` = `scratchpad/t3-harness-venv-g1` (its `.pth` ends at the G1 worktree `src`).
- `PYTHONPATH=src:.:tests`, `PYTHONDONTWRITEBYTECODE=1`.
- Python is the main `.venv` (3.12).
- Port 8000 was free before every part.
- Free disk at start: 27 GB. The parts ran one at a time, each with its own basetemp
  `/private/tmp/p1-pytest-r36s<part>-<ts>`, deleted after the part. `df -h /` was printed before
  each part (`scratchpad/r36/out/df.log`).

Command per part, from `scratchpad/r36/run-seq.sh`:

`.venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=… -rfEs --junitxml=… $(cat part)`

**Coverage finding on G1.** G1's part lists (`scratchpad/g1/parts`, made 2026-12-15) leave out 11
tracked test files that already existed at `65d867e`. So G1 did not run them. I added them as
part 5:

- test_h1b_lost_k01_end_to_end
- test_main_rental_caps
- test_main_rental_delete_check_wiring
- test_main_rental_host_screen
- test_main_rental_spool_loop
- test_main_rental_timing_prior
- test_operator_sheet_mac_side
- test_qualify_overhead_12_blocks
- test_rehearsal_dev_rehearsal
- test_t9_m1_close_units
- test_t9_v4_scripts

The union of all parts now equals `git ls-files tests/**/test_*.py`: 331 files.

| part | result | time |
|---|---|---|
| 5 (11 files missed by G1) | 160 passed | 24 s |
| 1 | **3 failed**, 1208 passed | 19 min |
| 2 | 891 passed, 1 skipped | 87 min |
| 3 | 1266 passed | 23 min |
| 4 | 1135 passed | 22 min |
| serial | 13 failed, 1639 passed, 9 skipped | 116 min |
| **total** | **6299 passed, 16 failed, 10 skipped, 0 xfailed** | |

- **Serial part.** The 13 failures are the same 13 MLX ids as G1. All are in `tests/baseline-failures.txt`.
- **Skips.** The 10 skips are the same as G1's. Only one line number moved in `test_t3_rental_day_chain.py`.
- **Part 1, new failures.** The 3 failing tests:
  - `test_routine_collection_deselects_slow_tests_and_gate_keeps_them`
  - `test_naming_the_file_runs_it`
  - `test_a_gate_run_may_not_skip_t3`
- **Cause.** `dd90185` (the G1 test-only fix) added a non-slow unit test,
  `test_expected_qualify_launches_matches_the_six_block_pin`, to `tests/test_t3_rental_day_chain.py`.
  `test_slow_test_policy.py` pins that file as slow-only, at exactly 2 tests:
  - "2 tests collected"
  - "1 failed, 1 skipped"
  - CHAIN not in routine collection

  The file now collects 3 tests.
- **Reproduced alone.** At `bdacd38` with no load, the file gives 3 failed, 1 passed. It still
  fails at the current HEAD `0c7124a`. G1 marked `dd90185` PASS after rerunning only
  `test_t3_rental_day_chain.py`, so G1 missed this.
- **Proposed fix (not done).** Move the new unit test and `_expected_qualify_launches` into their own
  file, so the chain file keeps its 2 slow tests. That changes no expected value, and neither file
  is in release.json `file_digests`. The other option is to change the pins in `test_slow_test_policy`,
  but that edits expected values (guardrail 6).
- **Load during the run.** My S11 timing runs ran beside the suite, including during the serial
  part. Serial gave the same result as G1, so the load did not change any outcome.
- **Commits after bdacd38.** Another session committed `4cd02ee`, `a3eb1ce` and `0c7124a` while I
  worked. They are test and docs only; the analysis hash is unchanged. I ran their 4 changed test
  files at `0c7124a`: 42 passed. The G1 worktree is back at `dd90185`.

## 2. Analysis code hash

The value is `178c6d01f6947633025bd74ce10beea50ba01d15de2a26ae7bbd57bc12ba491c`.

- The brief's command needs `sys.path` set to `.` and `src`.
- It is the same at `b849cf9`, `dd90185`, `bdacd38` and `0c7124a`. I recomputed it from
  `git archive` trees.
- `REQUIRED_ANALYSIS_SOURCE_FILES` is defined in `analysis/main/service_model.py:83`, not in
  `pipeline_v4`. It holds 39 files plus `uv.lock`:
  - 26 under `analysis/`
  - 9 under `src/paper1`: nvidia_contract, nvidia_calibration, storage, nvidia_replacement,
    nvidia_campaign, nvidia_raw_evidence, nvidia_runtime, vllm_admission, nvidia_evidence
  - wp5_attest, train_only_report_v4, length_checks, and `src/paper1/telemetry.py`

**Earlier pin.** There was no formal Task 16 pin before this one. The hash was recorded in the
rehearsal evidence (attest G4 and the gap1-6b report), and every recorded value reproduces exactly:

| evidence | commit | hash | inventory files that differ from bdacd38 |
|---|---|---|---|
| R2 run 3 (2026-12-14) | aa33550 | 2e6b940c… | pipeline_v4, campaign_rows, sealed_final, wp5_gates, coverage_gates_v4, h1b_scv1, nvidia_evidence, wp5_attest, train_only_report_v4 |
| R2 run 4 (2026-12-15) | 8809f82 | 767da89a… | pipeline_v4, sealed_final, wp5_gates, coverage_gates_v4, h1b_scv1 |
| run 4 Mac rerun | 4c38cc1 | f6b61f35… | pipeline_v4, sealed_final, wp5_gates, h1b_scv1 |
| run 4 Mac rerun 2 | b849cf9 | 178c6d01… | none |

None of these files changed after `b849cf9`. G1 at `dd90185`, T9 and the image all carry the same
hash.

## 3. Release

`environment/nvidia/release.json` SHA-256 is `67d562f38d79c01080ddaba14663bdf6e9cbe28ae8456b9e147462b5afb7c739`.

`verify_release_descriptor` returns:
- descriptor_verified True
- 104 files verified, none missing, none mismatched
- build_code `308717d7…`

The diff `dd90185..0c7124a` touches no release file. Nothing would need a release change.

## 4. S11

### The CLI in the plan does not exist

The plan's `s11_v4 --world … --design … --planning …` CLI is not in the code. `s11_v4` has only
two subcommands: `planning` and `merge`.

To time the world runs I called `run_world` from a scratch driver, `scratchpad/r36/world_run.py`:
- HOME = `scratchpad/r36/home`, so the real `~/paper1-results` was not touched.
- FINAL sizes reduced: E3 and E6 at 300. E6 reuses the E3 request streams, so it had to come down
  with E3.

A scratch glue script, `scratchpad/r36/compare.py`, maps the report onto
`compare_reference`, `mu_check` and `a3_compare`:
- verdicts come from `rq2_cells`, with deadline mapped to P_d0;
- MC SE comes from the cell's `mc_se_mean_error`.

The reviewer should accept or replace both scripts. Task 15's README §1 was never written: the
near-threshold list and the reduced-n timing.

### Measured run times

At E3/E6 n = 300 the FINAL tree holds 37 800 completions. Up to four S11 processes ran next to the
suite on a 10-core machine.

| world (design) | fit-dev 7B | freeze 7B (incl. G5) | 3B fit+freeze | evaluate | total |
|---|---|---|---|---|---|
| W1 (reference), synthetic | 123 s | 0.1 s | REFUSED at fit-dev 3B | — | 132 s |
| W1 (reference), `wp5="gates"` | 161 s | 0.2 s | none (no M3) | 36 s | 221 s |
| W2 (reference) | 647 s | 7 810 s | 44 s | 846 s | 9 356 s |
| W3 (reference) | 241 s | 3 523 s | 62 s | 711 s | 4 546 s |
| WP (signed) | ≈1 340 s | > 17 970 s (stopped by me, PID 3426, 03:29) | — | — | > 5.4 h |

### Projection to the full designs

`fit-dev` and `freeze` depend only on the DEV design, so those times carry over unchanged. I scaled
`evaluate` linearly with FINAL completions:
- reference: about 116 000 completions, ×3.1;
- signed: 249 328 completions, ×6.6.

| run | projected time |
|---|---|
| W2 | ≈ 3.1 h |
| W3 | ≈ 1.7 h |
| W1 (gates path) | ≈ 0.1 h |
| WP signed | ≥ 5 h freeze, + ≈ 0.4 h fit, + ≈ 1.5 h evaluate if its per-completion cost is like W2 → ≥ 7 h |

**Sum ≥ 12 h; in parallel, ≥ 7 h wall.** This is above the ~10 h line, so I stopped after
measuring.

Disk: each timing tree is about 0.7–0.8 GB. Full trees will be larger, roughly ×3 for the
reference worlds and ×6.6 for WP. Free disk now is 20 GB.

### W1 (reference) findings

The DEV design does not depend on FINAL n, so these are the real reference-design values.

**No eligible kernel.** Every kernel fails the mean-preservation band [0.97, 1.03]:
- gamma: ratio 0.992, CI [0.952, 1.032]
- lognormal: ratio 1.263
- the per-load ratios drift from about 1.05 at ρ 0.40 to about 0.93 at ρ 0.92

The Duan step does not fix it. As a result, `run_world` in synthetic mode refuses
(`UNSUPPORTED_NO_ELIGIBLE_KERNEL`: no 7B family to carry to 3B). Only `wp5="gates"` reaches
`evaluate`, and then only L1 and L1-const are scored. The M3 reference cells cannot be compared.

**μ̂ check FAIL** at c = 4 (3.02 %) and c = 16 (3.89 %). Both are within 3 SE, but they fail the
< 3 % rule at CL levels. I took SE as `used × rel_se` from `mu_hat.levels`; that mapping is my
assumption. W3 passes μ̂ (c = 16 off by 0.10 %).

### W2 and W3

Both have eligible kernels:
- W2: all six kernels eligible, winner gamma_rho.
- W3: weibull_rho eligible after smearing.

G5 is FAIL in both, as a diagnostic. At n = 300 the reference comparison is not meaningful (about
45 cells mismatch, from wide intervals), so I make no acceptance claim.

### Manifest check

In every finished timing run, every `source_inventory_sha256` (the two freeze receipts) equals
`178c6d01…`.

### Two probabilities

Re-run on the frozen chain, WP with the record 1 TRAIN cells, 120 replications (4 × 30, 24 min):

| probability | result | stop line 0.8 |
|---|---|---|
| P(at least one eligible kernel) | 120/120 = 1.00, Wilson [0.969, 1.00] | above |
| P(all TSV gates pass incl. c support to 16), conservative | 1.00 | above |
| P(all TSV gates pass incl. c support to 16), optimistic | 1.00 | above |
| 3B support 16 (beside) | 1.00 | — |

- Eligible kernels: lognormal_rho and gamma_rho, at step 1, in every replication.
- Smallest number of c = 1 rows: 179 for 7B, 262 for 3B.
- The replications and probabilities are identical to the 2026-12-08 bundle (`49dd2961…`), apart
  from the time fields. Output: `scratchpad/r36/planning/s11-planning-probabilities.json`
  (`f16b1d1a…`).

### A3

Not computed. WP signed did not reach `evaluate`. W1–W3 carry no A3, per the open question 4
proposal.

## 5. Not done or not verified

- No evidence bundle `docs/evidence/s11-frozen-chain-2026-12/`, no commit, no push.
- `graphify update` not run, because no code changed.
- No full-size S11 run: no reference acceptance, no A3 verdict, no key-cell report.
- The timing runs were measured under concurrent load, so the projections are linear estimates.
- Leftover `/private/tmp/p1-pytest-r36f-*`, `-r36p1-*` and `-r36w-*` directories predate my run and
  are not mine; I left them.

## 6. Decisions needed (for the reviewer)

1. **The `test_slow_test_policy` regression.** Approve the fix (move the unit test out of the chain
   file), then rerun part 1 and the serial part, or the full suite.
2. **W1.** Run it through `wp5="gates"` (L1 cells only), or record that W1 at the reference design
   has no eligible kernel and its μ̂ check fails at c = 4 and c = 16. Either way it changes what
   "W1 accepted" can mean. No world or tolerance was tuned.
3. **The S11 CLI and glue.** Write them as a Category A tool with tests, or accept the scratch
   driver and glue.
4. **Budget.** Full S11 is ≥ 7 h wall in parallel and ≥ 12 h summed. Accept it, or decide which
   parts are needed before P1.
