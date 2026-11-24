# Stage C collect, export, copy and terminate (C9–C13), rental 1, 2026-11-24

- **Result:** collect ended with 23 of 26 runs COMPLETE and 3 FAILED. The campaign state is `FAILED`. Export: `COPY_VERIFIED` on the Mac, with a second backup whose digest matches. Pod terminated at 2026-11-24T21:56:03Z.
- **Run by:** Claude Code, under the researcher's instruction "bạn tự động đi, đừng qua tôi nữa". Nguyen Quang Tuan (quangtuanitmo18) made the two resume decisions in chat (quoted below). The researcher has not reviewed this note.
- **This note reads no measured value.** It records what ran, what failed and why, and which deviations from the guide happened. Whether the pilot answers its questions is decided later, from the report on the exported data.

## Context

| Item | Value |
|---|---|
| Pod | Runpod `d85t784w9e1zzj`, US-WA-1, 1 × A100-SXM4-80GB, 2.19 USD/h, 12:11:15Z → terminated 21:56:03Z (9 h 45 min) |
| Image / release | `…@sha256:66d430de…9c67` (pass 2h) / `f054e2a9…be2c` (93 files). Mac `release-check --descriptor-only --offline`: `descriptor_verified: true`, 93 files, at commit `b00a27c` |
| Main authorization | `d235deea…ee17`, 86 400 s / 55 USD / 2.19 USD/h |
| Rehearsal | GO, see `../stage-c-rehearsal-2026-11-24/README.md` |

## Collect timeline (UTC)

| Invocation | Start → end | Outcome |
|---|---|---|
| C9 collect | 17:27:30 → 18:47:12 | 6 COMPLETE, then `main7b-E1-P05-FIXED_LENGTH-seed11` FAILED; `collect` rc 2, campaign PARTIAL |
| `resolve-unconfirmed-stop` | about 18:54 | `manifest/unconfirmed-stop-resolution.json` (sha256 `b422a554…05c6`); the stop of the P05 warmup left 1 in-flight request after cancel grace |
| Resume 1 (`c9b.sh`) | 18:55:12 → 19:23:15 | +5 COMPLETE, then `external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11` FAILED; rc 2. The guarded second resume in `c9b.sh` stopped itself (rc 3), as written: this failure was not the expected P05 one |
| Resume 2 (`c9c.sh`, collect 1) | 19:28:08 → 20:07:37 | +7 COMPLETE, then `main7b-E1-P05-FIXED_LENGTH-seed47` FAILED (expected); rc 2 |
| Resume 3 (`c9c.sh`, collect 2) | 20:07:40 → 21:16:39 | +5 COMPLETE, no runs left; final state FAILED; rc 2 (`CAMPAIGN_NOT_COMPLETE`), which is how `collect` ends when any run failed |

Final ledger (from the exported `manifest/campaign-ledger.json`): COMPLETE 23 (TRAIN 12, SELECTION 11), FAILED 3 (TRAIN 2, SELECTION 1), PLANNED 0, STARTED 0. `stop_confirmed: true`, `unsafe_unconfirmed_stop: false`, `engine_quiescence_confirmed: true`.

## The three failed runs

All three carry the reason code `WARMUP_CONVERGENCE_FAILED`. None of them reached measurement.

1. **`main7b-E1-P05-FIXED_LENGTH-seed11` and `-seed47`. Cause: warmup timeout, not non-convergence.** The cell is 4096 input tokens, 512 output tokens, sequential. One request takes about 6.3 s, so the pilot's `warmup_min` of 100 requests needs about 630 s. The pilot `warmup_timeout_s` is 600 (`configs/nvidia-campaign-v4-pilot.toml`, `PILOT_LIMITS` in `src/paper1/nvidia_contract.py`). Seed 11 stopped at 95 of 100 requests. The rehearsal did not include this cell, so the limit was never exercised before collect. A failed warmup marks the run FAILED and ends that `collect` invocation, so the rest of the campaign needed a resume.
2. **`external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11`. Likely cause: the client asked for the wrong model.** The run failed in 0.01 s with 4 failed requests and 0 completed. The vLLM log of that start has `404 The model 'main7b' does not exist`. The run came right after the server switched from the 7B model to the 3B model inside the resume-1 process. The client's model name is set on a server restart only when the watchdog has not halted (`restart_server`, `src/paper1/nvidia_runtime.py`). **Root cause not proven.** The same 7B→3B switch worked in the rehearsal, and in resume 2, which started with the 3B run `OPEN-DEV-3B-RHO075`, that run completed normally. To be reproduced with a test fixture before any fix (pass 3).

No run was retried. The failed runs stay FAILED in the ledger and in the export.

## Deviations from the guide on this rental

1. **More than one resume (guide C11 allows one).** The researcher chose, in chat, "Resume, accept P05 loss" after the first stop and "Resume again" after the second. Resume 2 ran under `c9c.sh`, which ran up to 4 `collect` invocations. Before invocations 2–4 it checked that every non-COMPLETE run was a known failure: a P05 warmup failure, or a 3B run with 0 completed and more than 0 failed requests. Anything else stopped the script.
2. **Manual checks in place of a second `resolve-unconfirmed-stop`.** The resolve command runs once per campaign. Its record stayed valid for the later resumes, which is a fail-open gap (pass 3). Before each later `collect`, the scripts ran `stop-owned` and checked: no lock files, no GPU compute process, port 8000 closed, no process referring to the campaign directory. Results: `c11-resume-checks-c9c-1.json` and `-2.json` (both `all_passed: true`). Resume 1 ran after the guide's own path: `resolve-unconfirmed-stop` and `stop-owned` (rc 0, port 8000 free). The checks file that `c9b.sh` would have written before its second resume does not exist, because the script stopped first (rc 3).
3. **The budget ledger undercounts the superseded qualify attempt 1** (3 767 s, 0.0006 USD), as noted in the rehearsal note. Ledger total at export: 31 934 s, 19.43 USD.

## Export, copy, backup, terminate

| Step | Result |
|---|---|
| C10 `stop-owned` | rc 0; port 8000 free; 0 GPU compute apps |
| C10 `verify --measurement-only` | rc 0 |
| C10 `export` → `/workspace/exports/nvidia-campaign-v4-pilot-export-001` | rc 0; `nvidia-campaign-v4-pilot.tar` 589 731 840 B, SHA-256 `17ac2c826e073f2620e02752e317cffc6ff7703d4881bca58bd91d8764b68991`; campaign dir 911 MB on the pod |
| C12 Mac free space | 70 GiB (more than 3 × the export) |
| C12 rsync + `verify-copy` | `~/paper1-results/nvidia-campaign-v4-pilot-rental1/export-001/`; Mac SHA-256 equals the pod's; `"state": "COPY_VERIFIED"`, completed 23, failed 3, partial 0, missing 0, source state `FAILED`, source ledger `46e64ac7…ff0f`, export inventory `535c9b36…fa4f` (`copy-receipt-001.json`) |
| C12 second backup | The researcher chose OneDrive (ITMO) in chat. New private folder `paper1-results-backup/nvidia-campaign-v4-pilot-rental1/` (export, receipts, pod stage logs); SHA-256 of the tar equals the Mac copy and C10. Whether OneDrive finished uploading to the cloud was not checked |
| Pod stage logs | `/workspace/c-logs` (scripts, logs, superseded qualify attempt 1) copied to `…/rental1/pod-c-logs/` before terminate |
| C13 terminate | `delete-pod` 204 at 21:56:03Z; `get-pod` then 404 |

## Cost

- Runpod pod billing for 2026-11-24, read right after terminate: **19.23 USD** (GPU 18.89, disk 0.34). The pod lived 9 h 45 min, which at 2.19 USD/h is about 21.3 USD. The billing read probably lags by about an hour. **Re-read the billing later before reporting a final figure.**
- The pilot's cost limit was 55 USD for the main authorization. The whole rental stayed below it.

## Pass-3 items found on this rental (not fixed; Category B where noted)

1. Make the warmup timeout scale with `warmup_min` × the per-request time of the cell (pilot and main). At main, P05 needs about 1 254 s against an 1 800 s timeout, a margin of only 30 %. Category B.
2. Report a warmup timeout with its own reason code, not `WARMUP_CONVERGENCE_FAILED`.
3. A failed run should not end the `collect` invocation; the next run should start. Category B (it changes the stop rule).
4. Check the budget during a stage. A cap overrun found only at the final check should not void a completed stage.
5. Add a feasibility check after estimate, before freeze: every cell's warmup and measurement must fit their limits.
6. The rehearsal should include the extreme cell of each run family (here P05 and the 7B→3B switch).
7. `resolve-unconfirmed-stop` is one-shot, but its record stays valid for later resumes (fail-open).
8. 3B model-name 404 after the 7B→3B switch: reproduce with a fixture, then fix.
9. The budget ledger records a SIGTERM'd stage at about 0 USD.
