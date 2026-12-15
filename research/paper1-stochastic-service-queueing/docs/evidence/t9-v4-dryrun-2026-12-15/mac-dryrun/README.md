# T9 v4 script set: Mac dry-run without docker (2026-12-15, round-19 C.2)

Engineering check of the scripts in `../scripts/` on the Mac host. No pod, no image, no docker, no fake-engine run: port 8000 was held by another app (Claude Science, PID not ours; not touched), so no step that starts the fake vLLM ran. Fake-engine data only; not NVIDIA evidence.

## What ran

| Step | How | Result | File |
|---|---|---|---|
| Syntax of the four shell scripts | `bash -n` (also pinned by `tests/test_t9_v4_scripts.py`) | pass | — |
| List coverage and the S5 command (G-a, G-c) | `tests/test_in_image_suite.py` | all 20 list entries are pytest calls of the v4 scripts, once each; `run-t9.sh` runs the sheet's S5 command once | — |
| S6 runtime_sha256 per campaign (G-d) | `t9_v4_post_checks runtime-sha` on R2 run 4's campaign tree (scratchpad copy, read only) | PASS: four different `evidence_sha256` (DEV, DEV-3B, top-up, FINAL), every capacity report and source copy bound to its calibrating campaign, `differing == []` | `runtime-sha.json` |
| S8 session states (item 9) | `t9_v4_post_checks session-states` on run 4's `pod/session-status-full.jsonl` | PASS: no `UNSEALED` in a COMPLETE run; counts equal run 4's | `session.json` |
| S8 admission defects | `../scripts/admission_check.sh` on run 4's exports (main `.venv` Python) | 0 defects on every archive (5, incl. the run-4 `before-closing-1` FINAL export) | `admission.jsonl` |
| S8 spool, pod side (G-f) | `t9_v4_post_checks spool` on run 4's scratch with its `outcomes.jsonl` | PASS on DEV, DEV-3B, top-up, FINAL. Finding: `_close` units = collect commands (DEV 2, FINAL 2), not one per campaign; the sheet's item 5 is corrected | `spool.json` |
| S7 with the real `mr-mac.sh`, separate `HOME` | `MR_DRYRUN=1` (prints the rsync and ssh commands instead of running them); the pull was stood in by a local copy of run 4's spools into the separate HOME; then the real ingest, pull log, and `verify-spool` against each export | DEV, DEV-3B, top-up: `SPOOL_VERIFIED`, rc 0; the stop-after-run command printed; the real `~/paper1-results/spool` was not touched. FINAL not pulled here (its spool was hash-checked by the pod-side check above) | `s7-dry.txt` |
| Fake `nvidia-smi` (G-e) | the production `_probe_foreign_gpu_pids` with and without `tests/t9/fake_nvidia_smi` on PATH (also in `tests/test_t9_v4_scripts.py`) | with: `""`; without: `ERROR:GPU_PROCESS_PROBE_FAILED` | — |
| `go-check` | `t9-mac.sh go-check 1.28 30` and `1.45 30` (example balance, not a balance read) | cost and cap printed; restated at 1.45 | `go-check.txt` |
| `delete-check` | synthetic input files (not kept) | MET with all three; NOT MET when one verify-copy fails | — |
| `bundle` | `t9-mac.sh bundle` with `T9_COMMIT=be42ae4` and the 2k build receipt as a stand-in (the v4 receipt exists only after the image build); archive in the scratchpad, not kept | release.json at the commit `7038d171…` (no STOP line); top-level `analysis configs docs tests`; the fake `nvidia-smi` is in the archive with mode 755; every file of `tests/in_image_suite.txt` (both sections) is in the archive, as are `t9_v4_post_checks.py`, the scripts and the sign helper. The SHA-256 of this stand-in archive is not the T9's | — |

## Left for the in-container dry-run on the Mac (after the image build)

Every pod step, in the image container with `/paper1-local-runner` and `/workspace/T9_LOCAL_DRYRUN`, port 8000 free: `p3`-`p6`, `run-t9.sh` S3-S9 (S3's Linux tests incl. `in_image_vllm` with `/usr/bin/python3`; S4; S5 with S5a on real Linux `/proc`: the negative probe must refuse `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED`, then the stub resolve; S6; S8; the S7 hand-over with `/workspace/spool`; S9), `after-t9.sh` (pack, `PACKED`, the copy wait), and from the Mac `s7` (ssh to the container), `copy`, `mac-steps`, `delete-check`, `s13`. Two things only that run can show:

1. Which shape the forced loss takes on Linux. If it is `CLIENT_TIMEOUT_CONFIRMED_STOP` (not the unconfirmed stop of run 4), the L4 checks inside `collect` reach the real GPU probe without the stub and that campaign stops (sheet §2.1, "L4 checks inside collect"): stop and report.
2. Whether S5 fits the time on the container's CPU (S5 4.5 h on the pod is a Mac figure).
