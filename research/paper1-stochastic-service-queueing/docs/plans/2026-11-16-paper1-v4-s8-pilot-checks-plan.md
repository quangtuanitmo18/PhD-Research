# Paper 1 — spec v4 item S8: pilot v4 config, measurement checks, KV sampling (implementation plan)

- **Date:** 2026-11-16
- **Status:** PLAN for review. Nothing in it is implemented. Questions in §2 need decisions
  before code; Q1, Q2 and Q5 touch what is sent or how a run is measured.
- **Sources:** spec `docs/plans/2026-11-14-paper1-v4-model-layer-spec.md` §S8; signed
  `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` §4 (checks M1–M9) and §7 (pilot v4);
  the S6 contract plan (Q8: pilot config belongs to S8); the release/pod reading (P5).
- **Read for this plan (author, on `2cf3e3d`):** `configs/nvidia-campaign-v3-pilot.toml`
  expanded with `expand_runs`; `src/paper1/nvidia_workload.py` (`_selector_v4`);
  `src/paper1/nvidia_runtime.py:5512-5530`, `:7180-7215` (telemetry thread);
  `src/paper1/nvidia_commands.py:5993-6016`, `:6108`; `analysis/adapter/`,
  `analysis/preregistered/`. Nothing was run on a GPU.

## 1. Findings that shape the plan

1. **"Pilot v3 cells as configured (31 runs)" cannot be written in schema 1.3.0 as they are.**
   The v3 pilot has 31 runs / 6 500 completions, seeds 11 (TRAIN) and 47 (SELECTION):
   - E1 P02–P05, FIXED_LENGTH **and NATURAL_EOS**, both splits (16 runs);
   - E2 Q01 (2 clients) and Q03 (8 clients) at 256/128, both modes, both splits (8 runs);
   - OPEN-DEV ρ 0.40 / 0.75 / 0.92, MIX1, both splits (6 runs; 0.92 SELECTION has 500);
   - PILOT/DIAG16 (16 clients, 256/128, NATURAL_EOS, TRAIN, diagnostic) (1 run).
   In campaign v4 an isolated-L NATURAL_EOS cell has no prompt rule (`_selector_v4` refuses
   it; the v3 rule was "equal weights over the non-EMPTY families"), E2 does not exist (the v4
   cell table has E1 FIXED_LENGTH P02–P05, CL-MIX1, OPEN-DEV, E3, E5, E6 and the 3B cells), and
   the v4 validator accepts only that table.
2. **A per-run telemetry sampler already exists in `collect`.** The production path gives
   `NvidiaRuntime` a `telemetry_sampler` that fetches the server's Prometheus metrics
   (`nvidia_commands.py:6016`); the runtime samples it from a daemon thread at
   `_telemetry_interval_s` during every run (`nvidia_runtime.py:7203-7215`) and stores the
   samples with the run. DR-4 M3 ("today sampled only in the Poisson probe") describes the
   calibration probe, not `collect`. Not read yet: the default interval, which metric names are
   kept (is `kv_cache_usage_perc` among them), and where the samples land in the raw evidence.
3. **That sampler is in band on the client side.** It runs in the load generator's process and
   shares the interpreter lock with the dispatcher, and each sample is an HTTP request to the
   server under test. The standing rule for this work is: KV peak sampling only out of band —
   a separate process, at most 1 Hz, never on the request path. An HTTP scrape of `/metrics` is
   served by the API server process, so "out of band" can only mean "not in the generator
   process"; it cannot mean "invisible to the server".
4. **M4 has no field today.** Generator lag needs the planned send time and `client_send_ns`
   per request; the adapter (C8) has the planned offset; the lag is computed offline.
5. **Pilot seeds.** The pilot contract allows only seeds 11 and 47 (`nvidia_contract.py`, the
   check cited in DR-4 §7); DR-4 already places the two long runs and the E6 run on them.

## 2. Questions

| # | Question | Proposal | Why it needs a decision |
|---|---|---|---|
| Q1 | What are the pilot v4 cells, given finding 1? | **Translate, do not copy.** (a) E1 P02–P05 FIXED_LENGTH, seeds 11 and 47, 200 each (8 runs) — as v3. (b) The 8 isolated E1 NATURAL_EOS runs and the 8 E2 runs are **dropped**: v4 estimates nothing from them (N comes from MIX1 runs, μ̂(c) from CL-MIX1). (c) CL-MIX1 k ∈ {1, 4, 16} × seeds 11, 47 × 200 (6 runs, DR-4 §7) — these also cover what E2 and DIAG16 probed (2, 8, 16 clients) on the v4 workload. (d) OPEN-DEV ρ 0.40 / 0.75 / 0.92 × seeds 11, 47 × 200, 0.92 seed 47 with 500 (6 runs, as v3). (e) Two long runs: OPEN-DEV-LONG ρ 0.75 seed 11 and ρ 0.92 seed 47, 5 000 each. (f) One E6 run, seed 11, 1 000, reusing the request sequence of the pilot's long ρ 0.75 run of seed 11. Total **23 runs, about 15 500 completions**, instead of "about 40 runs, 18 700". | The signed text says "pilot v3 cells as configured". Dropping 16 runs changes the signed pilot; it is a Category B change of a diagnostic campaign and needs a signed line. Alternative: keep E1 NATURAL_EOS by defining a v4 rule for an isolated bin (take the `(L, split)` cell in stored order) — more code on the measurement path for runs nothing uses. |
| Q2 | Which cell is the E6 pilot run's source? | The pilot has no E3. Proposal: `request_sequence_from = "OPEN-DEV-LONG/RHO075"` (the long run, seed 11, 5 500 attempts ≥ 1 100). The reuse rule itself is unchanged. | Fixes which requests the pilot E6 run sends. |
| Q3 | Stage and split of the long runs. | A new stage name `OPEN-DEV-LONG` in the pilot table only (TRAIN for seed 11, SELECTION for seed 47), not present in dev/final. The τ̂ of R4.6 is computed from them; they are PILOT data and never enter a fit (D-G3). | A new stage name in the v4 cell table (`V4_CAMPAIGNS` gains a pilot entry). |
| Q4 | Contract mode and release entry. | `nvidia-campaign-v4-pilot.toml`, schema 1.3.0, `PILOT_ONLY`; listed in the future `phase_campaigns_v4` block (P5). 7B only; no 3B cell in the pilot. | 3B is not in the pilot of DR-4 §7; confirm. |
| Q5 | KV peak sampling (M3) given findings 2–3. | **Do not add a second sampler and do not sample in the generator process.** (a) For campaign v4, `collect` starts one **separate OS process** per run that scrapes `/metrics` at 1 Hz and appends `{t, kv_cache_usage_perc, running, waiting}` to a per-run file; the in-process telemetry thread is switched off for 1.3.0. (b) The per-run report gives the peak and the number of samples; fewer samples than 0.8 × run seconds flags the run's M3 as `INCOMPLETE` (reported, run kept). (c) Whether a 1 Hz scrape perturbs the run is measured in the pilot, not assumed: one extra pilot run repeats OPEN-DEV ρ 0.75 seed 11 (200 completions) with the scraper off, and the report compares mean T and generator lag of the two runs (a 24th run). | This changes the runner on the measurement path (the spec lists it as an open authorisation, §5 item 3). Alternatives: keep the existing in-process thread (zero new code, but in band on the client); or sample only before and after the run (no peak). |
| Q6 | Where do M1, M2, M4, M5, M6, M7, M8, M9 run? | Offline, in a new `analysis/preregistered/measurement_checks_v4.py` over the adapter's rows, one JSON report per run and one per campaign: M1 `\|W + S − T\| ≤ 1 µs` per completed row (failure = run unusable); M2 preemption count (reported; > 0.1 % of requests in a cell → flag for a separate record); M4 p99 of `client_send − planned send` < 5 ms at ρ 0.92 and for every E6 run; M5 drain evidence present and `drained`; M6 the trajectory gate of S1 (reuse); M7 count of observations on the cap fallback (R3.10); M8 N repeatability on the repeat subset; M9 share of unresolved requests (> 1 % → p99 reported as a lower bound). No production code beyond Q5. | Thresholds are the signed ones; the only choices are report formats. Listed so the reviewer can see nothing new is introduced. |
| Q7 | M8 (N repeatability) with the label-free slice. | The repeat set of a cell is its first K positions (signed Q6 of S7). M8 compares, per prompt of the repeat set, the output length N across the runs of the same split that served it (NATURAL_EOS, temperature 0): share of prompts with identical N, and the distribution of the range of N. Reported, no gate. | Which statistic is reported is not fixed by R3.11. |
| Q8 | What does "done" mean for S8 before the GPU? | Config + contract + tests; the scraper process tested against a local fake `/metrics` endpoint; every check with a passing and a failing synthetic run (the spec's acceptance); the pilot config counted. The checks' behaviour on real evidence is first seen in the pilot. | States the limit of pre-GPU evidence. |

## 2a. Review of 2026-11-16 and the run table for signature

Decisions (researcher, chat, 2026-11-16; text prepared in the review session):

- The conversion of the pilot is acceptable in principle (the pilot is diagnostic). Conditions:
  keep the two long runs (about 5 000 at ρ 0.75 and 0.92, seeds 11 / 47) for τ̂, CL-MIX1 runs
  for G, one E6 run for generator lag, and at least one run of every v4 cell type (E1-min
  FIXED, OPEN-DEV, CL, E6, 3B) so that the full analysis chain is exercised. The signed line
  amending the counts of DR-4 §7 follows after the run table has been seen.
- Telemetry: replace the in-process thread by a separate 1 Hz process for v4 and measure its
  effect in the pilot — one run with the sampler on, one with it off, same cell. Criterion
  stated in advance: the p99 generator lag increases by at most 1 ms with the sampler on.

**Run table proposed for signature** (schema 1.3.0, `PILOT_ONLY`, seeds 11 → TRAIN and
47 → SELECTION; attempts = completions × 1.1):

| # | Stage / cell | Model | Mode, arrivals | Seeds | Completions per run | Runs | Completions | What it is for |
|---|---|---|---|---|---|---|---|---|
| 1 | E1 / P02–P05 (64/32, 256/128, 1024/256, 4096/512) | 7B | FIXED_LENGTH, sequential | 11, 47 | 200 | 8 | 1 600 | E1-min cell type; exact-fit prompts; S₀ path |
| 2 | CL-MIX1 / K01, K04, K16 | 7B | NATURAL_EOS, sequential (K01) / closed loop | 11, 47 | 200 | 6 | 1 200 | G and μ̂(c) path; C_adm levels 1, 4, 16 |
| 3 | OPEN-DEV / RHO040, RHO075, RHO092 | 7B | NATURAL_EOS, Poisson | 11, 47 | 200 (RHO092 seed 47: 500) | 6 | 1 500 | OPEN-DEV cell type at three loads |
| 4 | OPEN-DEV-LONG / RHO075 | 7B | NATURAL_EOS, Poisson | 11 | 5 000 | 1 | 5 000 | τ̂ (R4.6); source of the E6 run; CAP-CAL source of the pilot (7B) |
| 5 | OPEN-DEV-LONG / RHO092 | 7B | NATURAL_EOS, Poisson | 47 | 5 000 | 1 | 5 000 | τ̂; M4 at ρ 0.92; sampler **on** member of the pair |
| 6 | OPEN-DEV-NOSAMPLER / RHO092 | 7B | NATURAL_EOS, Poisson, **KV sampler off** | 47 | 1 000 | 1 | 1 000 | sampler **off** member of the pair |
| 7 | E6 / BURST075 (Gamma α = 0.5), requests of row 4 | 7B | NATURAL_EOS, Gamma renewal | 11 | 1 000 | 1 | 1 000 | E6 cell type; M4 under bursts; the reuse rule end to end |
| 8 | CL-MIX1-3B / K04 | 3B | NATURAL_EOS, closed loop | 11 | 200 | 1 | 200 | 3B cell type (closed loop) |
| 9 | OPEN-DEV-3B / RHO075 | 3B | NATURAL_EOS, Poisson | 11 | 1 000 | 1 | 1 000 | 3B cell type (open loop); CAP-CAL source of the pilot (3B) |
| | **Total** | | | | | **26** | **17 500** | |

Against the conditions: two long runs — rows 4, 5; CL-MIX1 for G — row 2; one E6 run — row 7;
every cell type — E1-min FIXED (1), OPEN-DEV (3), CL (2, 8), E6 (7), 3B (8, 9). E3 and E5 are
FINAL stages and are not run in a pilot; rows 4–5 and 9 exercise their code path (Poisson MIX1,
7B and 3B).

Points that follow from this table and need a yes or a change:

| # | Point | Proposal |
|---|---|---|
| Q9 | **The sampler pair cannot share a schedule.** Two runs with the same run id cannot exist, and a second run of the same cell and seed gets the same arrivals only through a new reuse rule. The pair therefore has different Poisson draws at the same rate. | Compare the p99 generator lag of row 6 (1 100 attempts, sampler off) with that of the **first 1 100 attempts** of row 5 (sampler on), both at ρ 0.92, seed 47. Report the difference with a bootstrap interval over requests; verdict `PASS` if the upper bound is at most 1 ms, `FAIL` if the lower bound is above 1 ms, otherwise `INCONCLUSIVE` (reported, the sampler stays on). Alternative: a reuse rule that also copies the measurement arrivals — an identical schedule, at the price of a second kind of reuse on the measurement path. |
| Q10 | **3B in the pilot means the pilot calibrates 3B too** (`estimate` calibrates every model that has runs in the campaign): one more CAP-CAL and DEADLINE-CAL, and a model switch. | Accept; it is also the first test of the 3B path before DEV-3B. If the pilot budget is tight, row 8 can go and row 9 alone keeps the 3B type. |
| Q11 | **CAP-CAL source in the pilot.** C2 names OPEN-DEV ρ 0.75 seed 11. In the pilot that run has 220 rows, fewer than the 1 100-request DEADLINE-CAL segment (the pool would be cycled five times). | For `nvidia-campaign-v4-pilot` only: 7B takes `OPEN-DEV-LONG/RHO075` seed 11 (5 500 rows), 3B takes `OPEN-DEV-3B/RHO075` seed 11 (1 100 rows); no seed-29 fallback exists in a pilot (seeds 11 and 47 only), so a failed ±3-point check refuses and is reported. Computed already from the run ids the table implies (the mark stream depends on the run id only; the method reproduces the known DEV result 270 / 262 / 267 / 301): 7B `…-pilot-main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11` first 1 100 requests 283 / 265 / 276 / 276, whole pool (5 500) 1 397 / 1 428 / 1 327 / 1 348 — **passes** (largest deviation 0.9 points); 3B `…-pilot-external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11` 266 / 293 / 268 / 273 on its 1 100 rows — **passes** (1.6 points). These hold only if the stage and cell names of the table are kept. |
| Q12 | **Totals.** | 26 runs and 17 500 completions replace "about 40 runs and 18 700" in DR-4 §7. |

## 3. Steps (after decisions; one commit each; new tests in new files)

1. Contract: the pilot cell table of Q1–Q4 (`V4_CAMPAIGNS["nvidia-campaign-v4-pilot"]`),
   `configs/nvidia-campaign-v4-pilot.toml`; tests of run counts, seeds, the E6 source.
2. Asset build and verify for the pilot config on the synthetic label-free slice (routing of
   `OPEN-DEV-LONG`, E6 reuse from it); the named CAP-CAL source for the pilot (to be read:
   the pilot has OPEN-DEV ρ 0.75 seed 11 TRAIN with 220 attempts — shorter than the 1 100-row
   DEADLINE-CAL segment; C2/C3 need a pilot rule, probably the long run. **Sub-question for the
   review.**)
3. The scraper process of Q5 and its switch in `collect` for 1.3.0; tests with a local fake
   endpoint; the old thread untouched for older schemas.
4. `measurement_checks_v4.py` (Q6, Q7) with one passing and one failing synthetic run per
   check; reports on the rehearsal tree.
5. Suites, hash sync, graph update; report.

## 4. Not in this plan

P4–P6 of the release/pod reading (the pilot entry of the release block is created there),
S11, wiring S10, S7 step 8, pass 2.

## 5. Status (2026-11-16, after signature)

Signed: `docs/decisions/2026-11-16-paper1-dr4-pilot-v4-run-table.md` (run table of §2a with
row 6 reusing row 5's rows **and** schedule; Q1–Q12).

| Step | State |
|---|---|
| 1. Contract and config | done: `v4_pilot_cell_table`, `configs/nvidia-campaign-v4-pilot.toml`, 26 runs / 17 500; stage names `OPEN-DEV-LONG`, `OPEN-DEV-NOSAMPLER`, `PILOT-E6`; cell `RHO092-S` for the 500-completion run |
| 2. Assets, reuse, CAP-CAL sources | done: schedule reuse rule (`reuses_arrival_schedule`), pilot CAP-CAL sources without a fallback seed; build and verify on the synthetic slice |
| 3. Out-of-band KV sampler | done: `paper1ctl kv-sample` (separate process, 1 Hz floor), `KvSampledBackend` around every run of a v4 campaign, off for `OPEN-DEV-NOSAMPLER`; the in-process thread is no longer created for v4 |
| 4. Offline checks | done as pure functions with a passing and a failing synthetic run each: `analysis/preregistered/measurement_checks_v4.py` (M1, M2, M3, M4, M5, M7, M8 per mark, M9, the sampler pair) |
| 5. Qualify | done: a reason is recorded for every exit; a failed attempt renames earlier QUALIFIED reports |

**Not done in S8, stated so that it is not assumed:**

- The checks are not yet fed from real evidence. `load_rows` gives what M1, M5, M8 and M9
  need (`w_ms`, `s_ms`, `t_ms`, status, drain evidence, prompt and N). M2 (preemption count),
  M4 (send time against the run origin) and M7 (cap-fallback count) need fields of the raw run
  bundle that the row reader does not expose; the reader of those fields and the per-campaign
  report writer are still to be written, and "each check produces a JSON report on the
  rehearsal tree" (the spec's acceptance) is therefore **not met yet**.
- M4 needs the send time relative to the measurement origin. Until the origin is read from the
  bundle, only a lag relative to the best-aligned request could be computed; that is not what
  DR-4 defines and is not implemented.
- The sampler has run against a local fake `/metrics` endpoint only, never against vLLM.
- `collect` end to end with the pilot config (S7 step 8) is not run.

## 6. Follow-up of 2026-11-16: collect end to end, reader, report

Done after the review of `36bc154`; see
`docs/plans/2026-11-16-paper1-v4-s7-step8-s8-report.md`. Collect runs end to end with the pilot
config on fake boundaries; the reader gives the M2 and M7 fields; the report has one row per
check and run with PASS / FAIL / NOT_COMPUTED and a reason. **M4 and the sampler pair are
NOT_COMPUTED on every tree the runtime writes today: the measurement origin is not recorded**
(finding F1 and decision D1 of that report). The two "not done" items of §5 above about the
reader and about collect are closed; the one about the origin is confirmed and open.
