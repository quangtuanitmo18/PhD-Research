# Container dry-run of DEV init -> freeze -> S5r with the 6-run set, 2026-12-16 (reviewer round-24 ruling B.5)

**Verdict: PASS.** In the release image on the Mac, the DEV campaign of the R2 driver ran init -> preflight -> qualify -> estimate -> `candidate-main` and `freeze` **with the pilot-2 timing prior** -> the DEV rehearsal (S5r), and `rehearsal-check` passed with the **6-run set** (`rehearsal_selection.l7_applied = true`). S5r took **1 096.6 s** (step sum 1 095.8 s; `rehearsal-collect` 1 088.3 s). No release file was touched and no defect was found in a release file (round-23 C.3 not triggered).

Engineering evidence only (guardrail 8): amd64 emulated on an arm64 Mac, faked hardware, fake engine. Not T9, not an A100 time.

## What ran

- Image `paper1-nvidia-harness:0.1.0` (manifest `8cfe7a89…`, image id `ed906b2b…`), release `b248208d…` (`pod/p2b-c3-hardware.txt`: RELEASE MATCHES THE BUNDLE).
- Bundle: `t9-mac.sh bundle` at `T9_COMMIT=d62ca42` (the commit that gives the driver's DEV freeze the prior), receipt from `docs/evidence/t9-v4-container-dryrun-2026-12-16/release-build-receipt.json`; `p2b`, `p3` through `scripts/ssh-shim` (docker exec, SSH-like `env -i`), as in round 23. `mac/bundle.sha256`.
- Container (fresh, no port published; `mac/containers-history.txt`):
  `docker run -d --platform linux/amd64 --name p1-t9v4-6run-20261216 -v <dir>/ws:/workspace -v <dir>/marker-file:/paper1-local-runner:ro -v ~/paper1-builds/assets-b248208d:<same path>:ro paper1-nvidia-harness:0.1.0`
  (`<dir>` = `~/paper1-builds/t9-v4-container-dryrun-2026-12-16-6run`). Asset root mounted read-only as in round 23 (p4 not run, same disk reason).
- `scripts/s5r-6run.sh` (run-t9.sh's preamble) runs `scripts/s5r_6run.py`: the driver's `run` set-up with the T9 S5 options (`--all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario --nvidia-smi-stub --rehearse-dev`), then only `campaign_front(DEV)`, `estimate(DEV)`, `freeze(DEV)`, `dev_rehearsal()`. No DEV collect, DEV-3B, FINAL (the ruling asked for DEV init -> freeze -> S5r).
- Faked: engine (`scenario` profile, base 1 000 ms, 0.4 ms per token), GPU probes (seam; fake `nvidia-smi` answers `gpu_name=NVIDIA A100-SXM4-80GB`), vCPU/RAM/disk (`T3_LOCAL_FAKE_HARDWARE=1`, `pod/t3-env.txt`).

## Results (`r2/outcomes.jsonl`)

| Step | Wall (s) |
|---|---|
| init / preflight | 7.5 / 50.9 |
| qualify | 962.0 |
| estimate | 1 030.5 |
| candidate-main (with `--timing-prior`) | 74.0 |
| freeze (with `--timing-prior`) | 115.6 |
| rehearsal-hash-before / init | 0.9 / 1.6 |
| **rehearsal-collect** | **1 088.3** |
| stop-owned / verify / export / verify-copy / check | 0.7 / 0.6 / 2.1 / 1.6 / 0.0 |
| **S5r total** (freeze end -> rehearsal-check end, `pod/s5r6-driver.log`) | **1 096.6** |

- DEV freeze: `qualification/feasibility-report.json` (`r2/dev-feasibility-report.json`, SHA-256 `f62accd2…`): `timing` `TIMING_PRIOR`, verdict `FEASIBLE`, 44 runs, fake-engine ETA upper 15 555 s, `share_of_max_seconds` 0.123 (driver cost approval 400 000 s). The scenario freeze binds `timing_prior_sha256` `e5a7d6b6…` and `feasibility_report_sha256` `f62accd2…` and holds 44 warm-up timeouts; E1-P05 seed 11: 4 819 s (`PRIOR_SAME_CELL`), CL-MIX1 K01-S seed 47: 4 095 s (`PRIOR_STAGE_BOUND`), the same values as the Mac computation with the release's functions (round-24 B.3).
- No `NO_TIMING_PRIOR` in any step log; the rehearsal collect's stderr is empty: **no `REHEARSAL_L7_NOT_APPLIED` line** (round-24 C: with a prior it must not be printed).
- Rehearsal ledger (`r2/rehearsal-ledger-excerpt.json`): `l7_applied` true; 6 runs, all COMPLETE, reason OK: CL-MIX1 K16 s11, OPEN-DEV RHO075 s11, E1 P03 s11 (family-first) + E1 P05 s11, OPEN-DEV RHO020 s11, CL-MIX1 K01-S s47 (L7). No stop reason, no rerun.
- `rehearsal-check` facts all true (init, marker, collect, stop_owned, verify, export, archive, verify_copy, copy_verified, dev_unchanged); no cap stop; no unsafe unconfirmed stop.

## Timing use (round-24 D)

S5r 6-run = 1 096.6 s emulated; × 1.12 (2k pod/container ratio, the ruling's factor for S5) = 1 228 s = 0.34 h. The T9 sheet and `t9-mac.sh go-check` take 0.34 h (cap 18 h).

## Also run in this container

`tests/test_t3_final_qualify_v4.py` (round-24 B.6), because host port 8000 is held by another app on the Mac: `scripts/b6-in-container.sh`; **1 passed in 1 402 s**, rc 0 (`pod/b6-final-qualify.log`, `pod/rc-b6`).

## Clean-up

The container (`adafe9cd2877…`) was stopped and removed by id at 2026-12-16T09:33:24Z (`mac/containers-history.txt`). Free disk after: 26 GB; work folder 835 MB. The work folder `~/paper1-builds/t9-v4-container-dryrun-2026-12-16-6run/` is kept (not deleted).
