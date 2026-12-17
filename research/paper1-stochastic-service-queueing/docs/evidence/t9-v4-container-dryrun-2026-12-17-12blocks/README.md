# Container dry-run of DEV init -> freeze -> S5r on the 12-block image, 2026-12-17 (reviewer round-33 ruling C)

**Verdict: PASS.** In the new image (release `67d562f3…`, 12-block qualify), the DEV campaign of the R2 driver ran init -> preflight -> qualify -> estimate -> `candidate-main` and `freeze` with the pilot-2 timing prior -> the DEV rehearsal (S5r) with the **6-run set**, and `rehearsal-check` passed. Qualify ran to completion with 12 blocks: **144 overhead rows (72 per model, 36 per cell), 134 fake-engine server starts, 1 884.1 s**. The host screen read all 12 blocks of every cell (`n_blocks` 12). S5r took **1 095.2 s**. No release file was touched and no release file showed a defect.

Engineering evidence only (guardrail 8): amd64 emulated on an arm64 Mac, faked hardware, fake engine. Not T9, not an A100 time, not NVIDIA evidence.

This repeats `docs/evidence/t9-v4-container-dryrun-2026-12-16-6run/` (same scripts, same driver steps) on the new image and release.

## What ran

- **Image:** local `paper1-nvidia-harness:0.1.0`, index (local image id) `f3d26c9e3171…`, whose only linux/amd64 manifest is **`sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01`** (`docker image ls --tree`). That equals the receipt's `oci_manifest_digest` / `built_image_digest`; receipt `built_image_id` `fb6a1a2e…`. **Not pushed.** The tag `tuanquang1811/paper1-nvidia-harness:0.1.0` (old image `273f5359…`) was not touched.
- **Receipt:** `release-build-receipt.json` here, copied byte-identically from `.worktrees/paper1-g1-gate/.../dist/nvidia-release/` (SHA-256 `c7ceada5…`), committed in `570e1fb` so that `t9-mac.sh bundle` can take it from git.
- **Release:** `67d562f38d79c01080ddaba14663bdf6e9cbe28ae8456b9e147462b5afb7c739` (release commit `dd90185`). In-container `sha256sum /opt/paper1/environment/nvidia/release.json` equals the bundle's (`pod/p2b-c3-hardware.txt`: RELEASE MATCHES THE BUNDLE). In-image `OVERHEAD_BLOCK_COUNT` = 12, `OVERHEAD_COVERAGE_MIN_BLOCKS` = 10.
- **Bundle:** `t9-mac.sh bundle` at **`T9_COMMIT=570e1fb`** (= `dd90185` + docs commits + this receipt + the t9-mac.sh release pin; `git diff dd90185 570e1fb -- tests analysis configs src environment` is empty), `T9_BUILD_RECEIPT=docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/release-build-receipt.json`; archive `d21503be…` (`mac/bundle.sha256`). `p2b`, `p3` through `scripts/ssh-shim` (docker exec, SSH-like `env -i`), as before: nofile 1 048 576, 0 RUNPOD markers, marker file present, no `nvidia-smi`, SHA OK for both files, `t3-venv` with pytest 9.1.1.
- **Container** (fresh, no port published: `22/tcp` exposed by the image but not bound; `mac/containers-history.txt`):
  `docker run -d --platform linux/amd64 --name p1-t9v4-12blk-20261217 -v <dir>/ws:/workspace -v <dir>/marker-file:/paper1-local-runner:ro -v ~/paper1-builds/assets-67d562f3:<same path>:ro paper1-nvidia-harness:0.1.0`
  (`<dir>` = `~/paper1-builds/t9-v4-container-dryrun-2026-12-17-12blocks`). Asset root `assets-67d562f3` mounted read-only (p4 not run, disk reason as before). Docker VM 10 vCPU, 7.75 GiB.
- `scripts/s5r-6run.sh` (run-t9.sh's preamble; only `T3_ASSET_ROOT` and the comment differ from the 2026-12-16-6run copy) runs `scripts/s5r_6run.py` (identical to the 2026-12-16-6run copy): the driver's `run` set-up with the T9 S5 options (`--all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario --nvidia-smi-stub --rehearse-dev`), then `campaign_front(DEV)`, `estimate(DEV)`, `freeze(DEV)`, `dev_rehearsal()`. No DEV collect, DEV-3B, top-up or FINAL.
- Faked: engine (`scenario` profile, base 1 000 ms, 0.4 ms per token), GPU probes (seam), vCPU/RAM/disk (`T3_LOCAL_FAKE_HARDWARE=1`, `pod/t3-env.txt`).

## Results (`r2/outcomes.jsonl`)

| Step | Wall (s) | 2026-12-16-6run (s) |
|---|---|---|
| init / preflight | 7.9 / 52.9 | 7.5 / 50.9 |
| stage / install / sign qualify | 2.7 / 1.0 / 0.2 | — |
| **qualify** | **1 884.1** | 962.0 |
| stage / install / sign estimate | 2.1 / 0.9 / 0.2 | — |
| estimate | 1 025.9 | 1 030.5 |
| candidate-main (with `--timing-prior`) | 70.8 | 74.0 |
| freeze (with `--timing-prior`) | 109.2 | 115.6 |
| rehearsal-hash-before / init | 0.9 / 1.3 | 0.9 / 1.6 |
| **rehearsal-collect** | **1 087.4** | 1 088.3 |
| stop-owned / verify / export / verify-copy / check | 0.6 / 0.5 / 2.0 / 1.5 / 0.0 | 0.7 / 0.6 / 2.1 / 1.6 / 0.0 |
| front -> freeze end (driver) | 3 158.3 | — |
| **S5r total** (freeze end -> rehearsal-check end, `pod/s5r6-driver.log`) | **1 095.2** | 1 096.6 |

Driver rc 0 (`pod/rc-s5r6`), 11:28:42Z -> 12:39:42Z (71 min).

### C.1 Qualify with 12 blocks (`r2/dev-qualification-report.json`, SHA-256 `7aa5d140…`)

- `status` QUALIFIED, `main_allowed` true, `reasons` [].
- `measurements`: **144 rows**; **72 per model** (main7b 72, external3b 72); **36 per cell** (model × regime burst4/burst32), block indices 0–11 in every cell; conditions A 48, B 48, C 48; `event_integrity_ok` true on all rows.
- `attempts_per_model` 6 048, `total_overhead_attempts` **12 096**.
- **Server starts: 134** fake-engine `launch-*.json` records written during qualify (between sign-qualify end 11:29:53Z and qualify end 12:01:17Z; none before, 2 after; `mac/qualify-server-launches.txt`). Equals the rule of `tests/test_t3_rental_day_chain.py::_expected_qualify_launches` (134 at 12 blocks, 70 at 6).
- **Wall time 1 884.1 s** (31.4 min), 1.96 × the 6-block qualify in the same kind of container (959.6 s in the 2026-12-16 S5, 962.0 s in the 6-run run).
- The brief's "144 rows per model" does not hold: the code (`nvidia_qualification.py:3017`, `:3031`) and the report give 144 in total, 72 per model, 36 per cell.

### C.2 Host screen on that report (`r2/host-screen-dev.json`)

`MR_DIR=<dir>/mr MR_CAMPAIGN_ID=nvidia-campaign-v4-dev mr-mac.sh host-screen r2/dev-qualification-report.json` (the real script, unchanged; rc 0):
`host-screen verdict HOST_OK (description only; blocks no step)`. All four cells have **`n_blocks` 12**, `noisy` false; sd of the per-block log(B/A): latency 0.0049–0.0069, makespan 0.0048–0.0109 (threshold 0.025); `problems` []; `report_sha256` `7aa5d140…` = the report above. The JSON prints `"n_blocks": 12` per cell; there is no separate line `n = 12`.

### Freeze and S5r

- DEV freeze: `r2/dev-feasibility-report.json` (SHA-256 `5eec0b98…`): `timing` `TIMING_PRIOR`, verdict **`FEASIBLE`**, 44 runs, ETA upper 15 455 s, `share_of_max_seconds` 0.123, limits `max_share` 0.7, `min_ratio` 1.5. The main manifest binds `timing_prior_sha256` `e5a7d6b6…` (same prior as 2026-12-16) and `feasibility_report_sha256` `5eec0b98…`.
- No `REHEARSAL_L7_NOT_APPLIED` and no `NO_TIMING_PRIOR` in any step log (grep over `/workspace/r2/logs` and `r2-out`); the rehearsal collect's stderr is empty (`r2/nvidia-campaign-v4-dev.rehearsal-collect.log`).
- Rehearsal ledger (`r2/rehearsal-ledger-excerpt.json`): `l7_applied` true; 6 runs, all COMPLETE, reason OK: CL-MIX1 K16 s11, OPEN-DEV RHO075 s11, E1 P03 s11 + E1 P05 s11, OPEN-DEV RHO020 s11, CL-MIX1 K01-S s47 (the same six as 2026-12-16-6run). No stop reason, no rerun.
- `rehearsal-check` PASS, facts all true: init, marker, collect, stop_owned, verify, export, archive, verify_copy, copy_verified, dev_unchanged; `cap_stop` false; `unsafe_unconfirmed_stop` false.

## Timing use (C.3)

The whole S5 was not re-run (the ruling asked for S5r). The sheet and `t9-mac.sh go-check` take (both × 1.12, as in round 24 D):

- S5 without S5r: 16 531 s (2026-12-16 container S5) + (1 884.1 / 959.6 − 1) × 5 043.4 s (all seven qualify steps of that S5: DEV 959.6, DEV-3B 919.0, top-up 939.7, top-up `--model` 290.7, FINAL 1 351.5, FINAL `--model` 291.3 + 291.6; the `--model` qualifies are scaled too, the conservative reading) = 21 390 s × 1.12 = **6.65 h** (was 5.14 h).
- S5r: 1 095.2 s × 1.12 = **0.34 h** (unchanged).
- S4: + (2 066.7 − 1 047.1) s × 1.12 = + 0.32 h (G1 serial-part duration of `test_t3_final_qualify_v4` at 12 vs 6 blocks), so the pod steps other than S5 are **2.32 h** (was 2.00 h).
- Expected **9.31 h**; hard cap 1.5 × 9.31 = 13.97 -> **14 h** (was 12 h). `t9-mac.sh go-check 1.28 <balance>` prints `expected 9.31 h (S1-S8, S10-S11 without S5 2.32 h + S5 6.65 h + S5r DEV rehearsal 0.34 h; S9 on the Mac, not billed) x 1.31 = 12.20 USD; hard cap 14 h x 1.31 = 18.34 USD`.

## Clean-up

The container (`1b335afe5be0…`) was stopped and removed by id at 2026-12-17T12:40:18Z (`mac/containers-history.txt`); the other container on the Mac (github-mcp-server) was not touched. Free disk: 30 GB before, 29 GB after; work folder 841 MB, kept (`~/paper1-builds/t9-v4-container-dryrun-2026-12-17-12blocks/`).

## Not covered here

- The whole S5 (DEV collect, DEV-3B, top-up, FINAL) on the new image; S5's new time is an estimate from the qualify ratio, not a measurement.
- S9 (the 2k chain and estimate scenarios) on the new image; it also runs qualify and will take longer.
- `hf download` + `prepare-assets` in this image (p4); native amd64 timing; the real SSH session; the image push and the registry digest.

## Files

| Path | What |
|---|---|
| `release-build-receipt.json` | build receipt of the image (`570e1fb`) |
| `mac/` | bundle SHA-256, tests commit, release SHA-256, disk before, launch time, containers, qualify server-start count |
| `pod/` | p2b, p3, driver log, rc, stamps, `t3-env.txt` |
| `r2/` | outcomes, qualification report, host screen JSON, feasibility report, rehearsal init / verify-copy / ledger excerpt, service profile, step logs (qualify, candidate-main, freeze, rehearsal-collect) |
| `scripts/` | `s5r-6run.sh`, `s5r_6run.py`, `ssh-shim` |
