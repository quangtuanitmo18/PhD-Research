# Reduced T9 (round 35 A): dry run in the image container on the Mac, 2026-12-17

**Verdict: PASS with one emulation finding.** The reduced T9 script set
(`docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts/`, sheet §3.2) ran end to end in a fresh container of the
image under test: bundle, p2b, p3, p5, p6, S3, S4, the DEV chain to `rehearsal-check`, pack, copy with SHA-256 match,
Mac steps (verify-copy, report and diagnostics, host-screen, the B.2 export check) and delete-check. Every pass
condition of round 35 A held, except one D4 timing test that failed under amd64 emulation (below).
The dry run found two script bugs on the Mac side and they are fixed: the copy-step line count and the folder that
report and diagnostics write to.

Engineering evidence only (guardrail 8): amd64 emulated on an arm64 Mac, faked hardware (`T3_LOCAL_FAKE_HARDWARE=1`),
fake vLLM engine, no GPU, no weights download (p4 not run; asset root mounted read-only). Not T9, not a pod time.
No pod, no billing, no push.

## Setup

- Image: local id `f3d26c9e3171` (linux/amd64 manifest `084c5cc5…` = the pushed digest, template `mtqg07i5m1`); in-image
  `release.json` `67d562f3…` (`pod/p2b-c3-hardware.txt`: RELEASE MATCHES THE BUNDLE).
- Bundle: `t9-mac-reduced.sh bundle`, `T9_COMMIT=0541095`, receipt
  `docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/release-build-receipt.json`; `t3-tests.tgz` `7c6527d3…`
  (`mac/bundle.sha256`); the archive holds both script sets (round-26 and reduced).
- Container (attempt 2): `docker run -d --platform linux/amd64 --name p1-t9v4-reduced2-20261217 -v <B>/ws:/workspace
  -v <B>/marker-file:/paper1-local-runner:ro -v ${A}:${A}:ro f3d26c9e3171`, `A=~/paper1-builds/assets-67d562f3`,
  `<B>=~/paper1-builds/t9-v4-reduced-dryrun-2026-12-17`. No port published (`PortBindings {}`). Docker VM 10 vCPU,
  7.75 GiB. `t9-mac-reduced.sh` steps through `scripts/ssh-shim` (`docker exec`, SSH-like `env -i`), as earlier dry runs.
- p6 with `T9_ASSET_ROOT` (accepted only in the local container) and a dry-run cap of start + 9 h (`mac/dryrun-cap.txt`).
- The SHA-256 of the three reduced scripts and of `after-t9.sh` as run: `pod/p6-start.txt`.

**Attempt 1 (13:34–13:48Z, discarded, `attempt1/`).** In zsh, `-v $A:$A:ro` treats `:r` as a modifier, so the asset
root was mounted at `…/assets-67d562f3o` (read-write, a path nothing reads). Nothing was written to the asset root
(`find -newer` empty). S4's `test_t3_final_qualify_v4` failed on the missing assets receipt. The DEV preflight refused
`PREFLIGHT_ASSETS_NOT_READY`, and the checks reported FAIL as designed (`rc-qualify-check` 1, `rc-rehearsal-check` 3).
The container was stopped and removed by id. Attempt 2 used `${A}`, and the mount reads back as `RW false`.

## Results (attempt 2; `t3-evidence/rc`)

| Step | Result | Wall time (container, emulated) |
|---|---|---|
| p2b / p3 / p5 | release matches; SHA OK both files; lag probe printed (12 rps p99 11.2 ms > 5.00 ms, emulation; informational) | p3 2 s |
| S3 probe / vLLM / unit | 9 / 2 / 5 passed (= T9 attempt 2) | 8 s (13:51:32 → 13:51:40Z) |
| S4 D4/D3 (11 files) | **111 passed, 1 failed**: `test_d4_send_path.py::test_slow_write_does_not_delay_sends` (send-lag p99 1.26–1.47 ms vs the 1.0 ms Linux limit; same failure in attempt 1; passed on the pod in T9 attempt 2) | 586.3 s |
| S4 below-marker 3 files (`--gate`, `/workspace` basetemp) | 17 passed (= T9 attempt 2), `test_t3_final_qualify_v4` at 12 blocks 2 715.4 s | 2 717.4 s |
| S4 total | | 3 305 s (→ 14:46:45Z) |
| DEV init / preflight | PASS | 7.7 / 49.3 s |
| **DEV qualify (12 blocks)** | PASS, **QUALIFIED, 144 rows** (72 per model, 36 per cell, blocks 0–11 in every cell, A/B/C 48 each, `event_integrity_ok` all true), **134 server starts** in the qualify window, 134 launch logs | **1 877.1 s**: E0/state probes 50.1 s, **main7b 913 s, external3b 914 s** (from the launch-log names, 1 s resolution; `t3-evidence/r2/qualify-check.json`) |
| estimate / candidate-main / freeze (timing prior) | PASS | 1 026.3 / 75.0 / 112.1 s |
| DEV init → freeze (driver) | | **3 154.5 s** |
| S5r (rehearsal init → collect 6-run → stop-owned → verify → export → verify-copy → check) | all PASS; `rehearsal-check` PASS, every fact true, `cap_stop` and `unsafe_unconfirmed_stop` false | **1 093.4 s** (collect 1 085.2 s) |
| qualify-check / rehearsal-check (pod side) | PASS / PASS | — |
| pack (`after-t9.sh`, round-26, unchanged) | 341 evidence files, 0 trace files; `PACKED` 15:57:43Z | 2 s |
| copy | SHA-256 match on 4 files (two archives, rehearsal tar and sums), `COPIED` 15:59:13Z (after the fix below) | about 1 min |
| mac-steps | RELEASE-OK, descriptor verified (104 files); **verify-copy rc 0, COPY_VERIFIED, rehearsal true**; report without the flag rc 2 (`REHEARSAL_DATA_WITHOUT_FLAG`, as required); report `--rehearsal` rc 0 (PASS 44, FAIL 0, NOT_COMPUTED 6); diagnostics `--rehearsal` rc 0; host-screen on the export's and on the pod's report: HOST_OK, `n_blocks` 12 in every cell, report `f3f874a1…`; export check PASS | 3 s |
| delete-check | DELETE CONDITIONS MET (1/1/1) | — |

DEV qualify report SHA-256 `f3f874a1a68fd7607e10d8269d48e3e002452d1af031c18748b1767d841a32c6`. It differs from the 12-block container dry run (`7aa5d140…`) because the timing values are measured anew in each run.

## B.2: an export with the 144-row qualify report

The DEV rehearsal export `/workspace/rehearsal/exports/dev-rehearsal-001/nvidia-campaign-v4-dev-REHEARSAL.tar`
already holds `qualification/qualification-report.json`, byte-identical to the pod's DEV report
(`mac/export-check.json`: both `f3f874a1…`, 144 rows). No DEV export step is added. On the Mac copy it passed:
verify-copy (COPY_VERIFIED), `measurement_report_v4 --rehearsal` and `diagnostics_v4 --rehearsal` (rc 0),
`mr-mac.sh host-screen` (the only `mr-mac.sh` step that reads a qualify report; real script, separate HOME and
MR_DIR), and `wp5_attest.abc_check` (G1 (c), the other Mac reader; QUALIFIED with A, B and C for both models).
Not run on it: `wp5_attest --gate G1` as a whole (it needs a DEV fit from a DEV collect, which the reduced T9 does not
run) and `t9_v4_post_checks runtime-sha` (needs all four campaigns).

## Fixes found by this dry run (in `t9-mac-reduced.sh`; test `test_the_reduced_copy_and_mac_steps_carry_the_dry_run_fixes`)

1. `copy`: on macOS, `wc -l < file` prints the count with leading spaces, so `= 4` never matched, and the first copy
   printed `STOP: SHA mismatch` although all four SHA-256 were equal (`mac/copy-first.log`). The count now uses `awk`.
   Re-run: SHA MATCH, `COPIED` touched before the 60-min wait of `after-t9.sh` ran out.
2. `mac-steps`: report and diagnostics refuse rehearsal output outside `~/paper1-results/rehearsal/`
   (`REHEARSAL_OUTPUT_OUTSIDE_RESULTS`, `mac/mac-steps-first.txt`). They now run with the T9 Mac HOME and write to
   `$HOME/paper1-results/rehearsal/` (guide C8R7). On the second run, verify-copy refused `FileExistsError`: receipts
   are write-once, and the first run had written one. That receipt was moved aside (it belongs to this dry run's Mac
   HOME), and `mac-steps` ran once more, giving the result above (`mac/mac-steps.txt`).

## Expected time and cap (go-check)

DEV init → freeze 3 154.5 s × 1.12 = **0.98 h**; S5r 1 093.4 s × 1.12 = **0.34 h** (both equal the go-check constants,
which came from the 12-block container run: 3 158.3 s and 1 095.2 s). Other pod steps, taken from the sheet:
0.1 + 0.3 + 0.1 + 1.12 (S4) + 0.2 + 0.2 = 2.02 h. Expected **3.34 h**. Cap 1.5 × 3.34 = 5.01, rounded up to the hour
= **6 h**, which is exactly the reviewer's ceiling. The S4 figure comes from the sheet (pod at 6 blocks plus the G1
growth × 1.12). The container's S4 took 0.92 h.

## Clean-up

The container of attempt 1 (`83c6386c7fb9…`) and of attempt 2 were stopped and removed by id
(`mac/containers-history.txt`). The github-mcp-server container (`1d7e4585ed87`) was not touched. Free disk: 29 GiB
before, 26 GiB after. The work folder (1.8 GB) is kept at `~/paper1-builds/t9-v4-reduced-dryrun-2026-12-17/`. That
folder holds `t9-evidence.tgz` `cde62c36…` and the rehearsal export; neither is committed (SHA-256 in
`mac/copied-sha256.txt`).

## Not covered

- Native amd64 / real pod timing; p4 (weights download and `prepare-assets` in this image); the real SSH session; the hard-cap
  kill path; the MCP pod and volume deletion.
- Whether the D4 send-lag test passes on the pod for this image (it passed for `8cfe7a89` in T9 attempt 2; the test,
  `nvidia_runtime` and the send path are unchanged).
- The checks of the full T9 that the reduced T9 does not repeat (sheet §3.2, table B.1).
