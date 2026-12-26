# Dry-run of the whole T9 sheet (§16) in the image 2k container on the Mac, 2026-11-30

**Verdict.** Every step of the sheet ran end to end with the same scripts and commands the pod run will use. The T3 chain test suite passed (13/13). The remaining failure and the shortfalls below are effects of emulation, to be read on the pod.

What ran:
- Mac side: bundle → p2b → p3 → p4 → p5 → p6 → copy (SHA match, `COPIED`) → mac-steps (C8R6–C8R7).
- Pod side: step-1 benchmarks → D4/D3 tests → chain and scenarios → wrap-up and packing.

Results:
- The D4/D3 tests: 111/112 passed. The one failure is the Linux p99 < 1 ms threshold under emulation, accepted by the reviewer as an emulation baseline.
- The dry-run found three defects in my own scripts (D1–D3, below). All three are fixed.

This is engineering evidence only (guardrail 8). It is not T9:
- the image is amd64 under emulation on an arm64 Mac (Docker VM: 10 vCPU, 8 GB);
- `/workspace` is a bind mount of the Mac's SSD (`fakeowner`), not a network volume;
- the hardware thresholds of the preflight were faked (below).

## Setup

**Image and release.**
- Image 2k: manifest `sha256:ff1e9ef0…9528`, loaded index `303d9905…`, release `ea14a2cf…` (`../pass2k-build-2026-11/`).

**Container.**
- `docker run -d --platform linux/amd64 -p 127.0.0.1:2299:22 -e PUBLIC_KEY=… -v <ws>:/workspace -v <marker>:/paper1-local-runner:ro <image>`.
- The network is on, for `uv pip install pytest` and the `hf download` metadata calls, exactly as on the pod.
- All Mac→pod commands went over the image's own sshd, by non-interactive SSH, exactly as on the pod.

**Faked hardware.**
- `run-t9.sh` sets `T3_LOCAL_FAKE_HARDWARE=1` only when both the `/paper1-local-runner` mount and `/workspace/T9_LOCAL_DRYRUN` exist. Neither exists on a pod, and the seam refuses the switch on a pod anyway (A4).
- `t3-env.txt` shows `T3_LOCAL_FAKE_HARDWARE=1` here. It must show `<unset>` on the pod.

**Tests bundle.**
- `t3-tests.tgz` from `7373847` (`mac/tests-commit.txt`, `mac/bundle.sha256`): tests, analysis, configs, the sign helper, the N7 tool and `scripts/`.

**Weights.**
- `hf download` ran exactly as on the pod, against an APFS clone of the Mac's cache.
- It was first checked with `--dry-run`: "Will download 0 files (out of 14)" (`pod/p4-hf-dry-run.txt`). No weights were downloaded.

## Step results

### Mac and pod setup

| Step | Result | File |
|---|---|---|
| bundle | first attempt failed: **D1** (see below); after the fix, archive `2375310c…` | `mac/bundle.sha256` |
| p2b | `nofile` hard 1 048 576; the release in the image equals the bundle's (`ea14a2cf…`); 0 RUNPOD markers; the marker is present (local only) | `pod/p2b-c3-hardware.txt` |
| p3 | SHA OK for both files; `t3-venv` has pytest 9.1.1; the harness venv has no pytest; the scripts are in place | `pod/p3-copy-venv.txt` |
| p4 | 7B and 3B `hf download` rc 0 (0 bytes); REVISION SHAs equal the 2j pod's; `prepare-assets` rc 0 in 76 s, `execution_ready` | `pod/p4.txt` |
| p5 | `lag_probe`: dispatch p99 6.7 ms at 6 rps (emulation; 0.64 ms on the 2j pod); 9 cgroup and mount probe tests passed | `pod/p5-lag-before.txt` |
| p6 | the SHA-256 of the scripts printed; tmux `t3` and `wrap` sessions started 17:24:41Z; hard cap +14 h | `pod/p6-start.txt` |

### Step 1 (10 min, `t3-evidence/step1/`)

| Measure | Network side: bind mount (`/workspace`) | Container disk (`/root`) |
|---|---|---|
| N7 at 4.6 / 4.3 / 6.7 req/s: late sends | 0 / 0 / 0 | 0 / 0 / 0 |
| N7 dispatch lag p99 (ms) | 1.01 / 1.04 / 1.14 | 1.15 / 1.34 / 1.42 |
| Closed loop, 32 tokens | 410 req/s | 395 req/s |
| Closed loop, 1 024 tokens | 146 req/s | 158 req/s (**network side 7.7 % lower**) |
| `persist()` median | 0.65 ms | 0.22 ms |

On note §9 item 2 (closed-loop ceiling within 5 %): it holds at 32 tokens but not at 1 024 tokens here. The network-side disk in the dry-run is a bind mount under emulation, so the item is decided on the pod.

### D4/D3 tests in the image (10 min, `t3-evidence/d4-*`)

Result: **111 passed, 1 failed.**
- **R3 sweep: 13/13 passed** (all 8 send paths).
- Passed in every other file: `budget_writer` 20, `watchdog_persist` 13, `crash_resume` 2, `o4_confirmed_timeout` 15, `signals` 4, `readers` 5, `interrupt_race` 14, `closed_loop_stop` 11, D3 9, `send_path` 5 of 6.
- **The failure:** `test_d4_send_path.py::test_slow_write_does_not_delay_sends`, at the Linux p99 < 1 ms threshold.
  - p99 was 1.21 / 0.99 / 1.05 ms, with 0 late sends.
  - Lag during writes (max 1.10 ms) was not above lag outside writes (max 1.24 ms).
  - Reviewer ruling of 2026-11-30: accepted as an emulation baseline. If it fails on the pod there is no rerun; the result is reported and the reviewer decides.

### T3 chain and scenarios under `--gate` (3 h 34 min, `t3-evidence/junit.xml`)

**Result: 13 passed, rc 0.**
- `test_production_qualify_on_the_fake_engine`: 930 s.
- `test_full_rental_day_chain_on_linux`: 9 485 s.
  - This covers preflight, qualify, the estimate with the `/metrics` fault and then the real estimate, freeze, and the rehearsal (init, collect, stop-owned, verify, export, verify-copy).
  - Then the reduced pilot: SIGTERM and resume; the 3B run; SIGKILL, stop-owned and resume; E1; the `/metrics` fault; and the cap-on-the-wire check.
  - On the Mac at 2j this test failed on a stale pid file.
- The scenarios: UNRESOLVED 1 258 s, DISAGREE 342 s, PROBE_TIMEOUT 814 s.
  - The scenario campaign resolved at **13.16 req/s**, its designed rate (note §9 item 4). Before D4 it was capped near 10.
- Plus 8 quick tests.

### Wrap-up (`after-t9.sh`, 21:19:03–21:19:15Z)

**Checks:**
- Unit tests: 5 passed, no skip.
- `t9_post_checks`: rc 0, all PASS. That covers no orphan, port free, stop-owned rc 0; W-1 window counts for every run; `warmup_rule`; cap on the wire; and the rehearsal export chained to the freeze pin.
- The pilot ledger is identical to the 2j pod's (`post-checks.json`).
- T6: 230 servers launched, 230 signalled and reached `finally_end`; 0 not finished, 0 stale pid files.
- Prompt scan: empty.

**Packing:**
- Packed 730 evidence files and 119 trace files.
- `PACKED` was written; the pod noted `COPIED` after 31 s and exited (no `kill 1`).

**D4 extraction, per qualification replicate** (`d4-extract-per-replicate.json`, the updated extractor run on the copied evidence):

| Campaign | Replicates | Status | `read_errors` | Join timed out | `d16_at_stop` / target | Attempts / budget | Share at c = 16 |
|---|---|---|---|---|---|---|---|
| chain, 7B | 2 | RESOLVED | 0 | no | 1600 / 1600 | 1740, 1750 / 3432 | 0.982, 0.980 |
| chain, 3B | 2 | RESOLVED | 0 | no | 1600 / 1600 | 1739, 1741 / 3432 | 0.981, 0.982 |
| scenario fixture, 7B | 2 | RESOLVED | 0 | no | 1600 / 1600 | 1859, 1844 / 3432 | 0.924, 0.926 |
| in-process forced error | 2 | UNRESOLVED, `COMPLETION_RATIO_BELOW_099` (as designed) | 0 | no | 153 / 150 | 354, 342 / 532 | 0.707, 0.734 |

- The 2j chain read 0.62 for the share at c = 16. (The rehearsal copies the chain's qualification read-only, so its rows repeat the chain's.)
- **`record_age_max_ms`:** every one of the 25 `run-timings.json` found on the pod is v2, with values from 967.6 to 1 033.8 ms and `writer_errors` 0. That is 16 qualification replicates and 9 collect runs (`t3-evidence/d4-extract.json`).
- The three runs ended by SIGTERM, SIGKILL and the `/metrics` fault have no `run-timings.json`. The SIGTERM run's directory holds `failure-artifact.json` only. Recorded as an observation for the reviewer.

### Copy and the Mac steps

- **copy:** both archives copied, SHA-256 matched (`mac/sha256-mac.txt` against `pod/packed.txt`), the rehearsal export copied, `COPIED` touched.
- **mac-steps (C8R6–C8R7):**
  - `verify-copy` rc 0; `RELEASE-OK`; `release-check` true / 99;
  - the three workload files are present;
  - report without `--rehearsal` rc 2;
  - report with the repo inventory rc 2 (`ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`);
  - report rc 0; diagnostics rc 0;
  - the report carries `budget_record` for 4 of 4 runs: v2, `record_age_max_ms` 989–1 001 ms (`mac/mac-steps.txt`).

## Defects the dry-run found (all in my T9 scripts, none in `src`)

- **D1.** `t9-mac.sh bundle`: `git archive <commit>:<dir>` ran from a subdirectory, so the pathspecs failed with "pathspec 'tests' did not match any files". Fixed in `7373847` (archive from the top level; stop on failure).
- **D2.** `t9-mac.sh mac-steps`: the `budget_record` count read the report's `runs` as a list. It is a dict by run id, so the count printed "0 of 0". Fixed: it prints 4 of 4 with the values.
- **D3.** `after-t9.sh`: the replicate-diff `find -path '*/qualification/capacity-*.json'` also matched every JSON under `capacity-cl/` (in `-path`, `*` matches `/`). The 2j T9 had the same noise. Fixed with `! -path '*/capacity-cl/*'`, and tried on the copied tree: 4 rows.

D2 and D3 are fixed in the scripts after the run. The bundle for the pod T9 is made from the commit that carries them, and `p6` prints the scripts' SHA-256.

## What the dry-run could not cover (T9 on the pod must)

- Native amd64 Linux timing:
  - the p99 < 1 ms threshold;
  - `lag_probe`;
  - estimate durations;
  - the closed-loop ceiling on a real network volume against the container disk (note §9 item 2).
- The real hardware probes (vCPU, RAM, free disk on a network volume): faked here.
- The RunPod network volume (fuse) and its `persist()` cost; here `/workspace` was the Mac's SSD.
- The 60-min copy wait ending in `kill 1`: not reached, because the Mac copied at once.
- The hard-cap path: not reached (the run ended in 3 h 54 min against a 14 h cap).
- Pod creation, the template with registry credentials, and the image pull from Docker Hub: the image is not pushed.

## Step 1 rerun for M2 (reviewer, 2026-11-30)

Step 1 changed after the reviewer's M2:
- `client_ceiling` runs three times per disk, interleaved;
- the new `scripts/ceiling_compare.py` compares the medians and reports the spread;
- the N7 tool runs once per disk.

**How it was rerun.** In the same 2k container (restarted). Both scripts were copied over SSH, with matching SHA-256 on both sides (`step1-bench.sh` `a1b61c9d…`, `ceiling_compare.py` `1953f329…`). They ran as `run-t9.sh` calls them, with output to `/workspace/step1-try/out`. Run time 24 min, every rc 0. Results are in `step1-rerun-m2/`.

| Closed loop | Network side: bind mount, 3 runs (median) | Container disk, 3 runs (median) | Median difference | Spread within a disk |
|---|---|---|---|---|
| 32 tokens | 403 / 346 / 342 (346) | 341 / 393 / 337 (341) | +1.5 % | 18 % / 16 % |
| 1 024 tokens | 151 / 143 / 143 (143) | 147 / 161 / 145 (147) | −2.8 % | 6 % / 11 % |

**Reading the result.**
- `ceiling-compare.json` verdict: `WITHIN_5_PERCENT`.
- Under emulation, the spread within one disk (6–18 %) is larger than the dry-run's single-run gap (−7.7 %), so that gap was within run-to-run noise.
- `persist()` median per run: 0.60–0.64 ms on the network side and 0.22–0.23 ms on the container disk.
- M2 is decided on the pod's network volume.

The real step-1 time on the pod is to be measured; the sheet now expects about 20 min.
