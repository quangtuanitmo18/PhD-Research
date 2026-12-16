# T9 on the v4 main-rental image (release b248208d; was 7038d171 before the re-sync of 2026-12-15): sheet (Paper 1, 2026-12-15)

**Status:** DRAFT, for the reviewer (round-18 ruling item 7 (b), batch plan `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md:513`). Accepted as the basis by the reviewer's round-19 ruling B (batch plan, "Round-19 ruling"); the answers to §9 and the four additions (B items 8-10, pod deletion) are applied below (2026-12-15, round-19 C.2). The script set is written (§2) and dry-run on the Mac as far as possible without docker (§2.2). **Round 20 (2026-12-15, reviewer round-20 ruling B.1, B.3, B.4, C.0 (a) 4):** the script set is now `docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts/` (§2), S5 runs the DEV rehearsal (`--rehearse-dev`, S5r), S4's log names its basetemp, item 5 states the expected `_close` count per campaign, and S13's schedule-hashes digest is confirmed (B.1). Not approved for running. Nothing here is run: no pod, no image build, no push. The image build and T9 are billable and each waits for the researcher's explicit yes (batch plan `:502`).

**Order (accepted, batch plan `:374`):** G1 (PASS on `3d6b8de`) → image build → **T9 (this sheet)** → Plan D Task 16 → main rental.

**Basis.** The earlier T9 sheets (CPU-pod sheet `docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md` §8–§16, §16.1), the T9 on image 2k (`docs/evidence/t9-2k-2026-12-01/README.md`, commit `094be13`, cost 6.71 USD), its dry-run and scripts (`docs/evidence/t9-2k-dryrun-2026-11-30/scripts/`), the R2 run 4 three-campaign rehearsal on the Mac (`docs/evidence/three-campaign-rehearsal-2026-12-15/README.md`), the pinned in-image list (`tests/in_image_suite.txt`) and the G1 JUnit files (skip reasons, durations).

**Labels.** "Read" = verified by reading the named file and line. "Inferred" = my reading, not run. Times and costs are planning figures, not measurements (CLAUDE.md guardrail 8); fake-engine results are engineering evidence only.

## 1. Pod, rate, disk

| Item | Value | Source |
|---|---|---|
| Pod class | Runpod `cpu3g`, 32 vCPU / 128 GB, Secure | as T9 on 2k (README table "Pod") |
| Hourly rate assumed | **1.28 USD/h** compute; **1.31 USD/h effective** incl. storage (6.71 USD over 5.14 h, 18:52:30 → about 00:01) | T9-2k README "Pod" and "Cost" rows; **not re-queried** (rule of this task). Read again at the "go" |
| Fallback class | smaller class only if P2b shows ≥ 16 effective vCPU and ≥ 64 GB; else delete at once and report | CPU-pod sheet §16 "Pod class" |
| Disk | **no network volume**; a 200 GB pod volume disk at `/workspace` (local), as the main rental and pilot 2 use | P1 draft §10 R1; pilot-2 run table `docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md:256` |
| Why no network volume (change from 2k) | the main rental has none, so T9 mirrors its storage; it also removes the fuse write time that caused the five 2k D4 failures (2k README M5; K1–K5 `647d1c0`) | inferred |
| Consequence | the pod is terminated with its data at deletion: nothing is deleted before the Mac copy is SHA-matched (as 2k M7) | 2k README M7 |

The 2k network-volume comparison (2k step 1, M1/M2) is **dropped** (round-19 ruling B.3).

## 2. Script set and in-image test list

- **The test list is defined by `tests/in_image_suite.txt`** (read). Format: one pytest file per line, optional `| <-k expression>`. `tests/test_in_image_suite.py` checks the entries **above** the marker line against the 2026-11-30 scripts (files and `-k` filters) and refuses any listed file that runs git. Entries **below** the marker ("added after the 2026-11-30 T9 scripts", ruling 2026-12-10 Q44/Q46) are not compared with any script (read, `tests/in_image_suite.txt` header and marker).
- Above the marker (16 entries): the 11 D4/D3 files, `test_t3_rental_day_chain.py` and `t3_fake_vllm/test_estimate_v4_chain_scenarios.py` (`--gate`), the after-T9 unit tests (two files, `-k "signal_mid_command or sigkill or holding_the_port or handler_raises"`), and the pass2d probe tests (`-k "cgroup_cpu_accounting or workspace_disk_probe or listening_sockets or default_mounts"`).
- Below the marker (3 entries, **new since 2026-11-30, in the list**): `tests/test_t3_final_qualify_v4.py`, `tests/test_q44_replacement_installed_layout.py`, `tests/test_v4_final_collect_model_freeze.py`.
- **Script set of round 20 (the one T9 runs):** `docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts/`, a copy of the round-19 set below placed beside it, because that set is the evidence of its Mac dry-run (`docs/evidence/t9-v4-dryrun-2026-12-15/mac-dryrun/`) and is not edited. Changes, all in `run-t9.sh` (the other files differ only in their own folder path): S4 writes the basetemp and the disk of the three below-marker files at the head of `s4-new.log` (ruling B.4); S5 adds `--rehearse-dev` (ruling C.0 (a) 4); the S8 spool check (`t9_v4_post_checks spool`) compares `_close` units with the expected count of item 5 (ruling B.3). The release check of `t9-mac.sh bundle` greps `b248208d` since the re-sync after the signed rehearsal-cap record (2026-12-15; was `7038d171`).
- **Round-19 script set (written, round-19 C.2; kept as evidence):** `docs/evidence/t9-v4-dryrun-2026-12-15/scripts/` (the 2k scripts are evidence and stay unchanged, §16.1). Same shape as 2k: `t9-mac.sh` (Mac driver; every pod command is in it; steps `go-check`, `bundle`, `p2b`-`p6`, `status`, `s7`, `copy`, `mac-steps`, `delete-check`, `s13`), `run-t9.sh` (pod, tmux: S3, S4, S5/S5a, S6, S8, the S7 wait, S9), `after-t9.sh` (pod, tmux: S10), `admission_check.sh` (S8; copy of R2 run 4's), and unchanged copies of the 2k `lag_probe.py` and `t9_d4_extract.py`. Test-side helpers: `tests/t3_fake_vllm/t9_v4_post_checks.py` (S6, S8, pod-side spool check) and the fake `nvidia-smi` `tests/t9/fake_nvidia_smi/nvidia-smi` (S5a). `p6` prints their SHA-256. Pinned by `tests/test_in_image_suite.py` (every list line once, the S5 command) and `tests/test_t9_v4_scripts.py` (step order, basetemps, stub scope, steps, syntax).
- **Dry-run first** in the image container on the Mac (renting rule of 2026-11-30; memory "dry-run before pod"), every step with its exact flags and paths. Not billable.

### 2.1 Gaps in the in-image list (closed 2026-12-15, round-19 C.2; test code, list and scripts only, no release file)

| # | Gap | Proposal |
|---|---|---|
| G-a | `tests/test_in_image_suite.py` compares only the above-marker entries with the (2k) scripts. Nothing checks that the new script set runs the three below-marker files. | Extend the check to the new script set (all entries, both sections), keeping the 2k comparison as is. |
| G-b | `test_nvidia_preflight_pass2d.py::test_in_image_vllm_source_exposes_the_pinned_kv_metric` and `::test_in_image_vllm_request_logging_is_off_by_default` are **not in the list**. They skip without `PAPER1_UPSTREAM_PYTHON` (read, `tests/test_nvidia_preflight_pass2d.py:486-514`). They ran last at the image-2i build exercise (`docs/evidence/pass2i-build-2026-11/README.md:88-89`), not at any T9. | Add a list line `tests/test_nvidia_preflight_pass2d.py | in_image_vllm` and run it at T9 step S3 with `PAPER1_UPSTREAM_PYTHON` set to the image's vLLM Python. |
| G-c | The R2 three-campaign driver (`tests/t3_fake_vllm/rehearsal_three_campaigns.py`) is a script, not a pytest file, so the list format cannot name it. | A "scripts" section in the list, or a sheet-only step (S5) with its command pinned in `run-t9.sh`. Reviewer chooses. |
| G-d | No test or post-check reads the three campaign preflights **on the pod** and prints per-campaign `runtime_sha256` with the stable-field comparison. The unit test `tests/test_t3_fake_hardware_per_campaign.py:69` covers it with seam answers only. | A small test-side post-check (S6 below), calling the production `compare_preflight_stable_fields`. |
| G-e | On Linux the driver runs the production `resolve-unconfirmed-stop` with no seam (read, `rehearsal_three_campaigns.py:1313`, `:499-504`). Its GPU probe calls `nvidia-smi` (read, `src/paper1/nvidia_qualification.py:766-830`); no `nvidia-smi` stub exists under `tests/` (read: `find tests -name "nvidia-smi*"` empty). On a CPU pod without `nvidia-smi` the probe returns `ERROR:GPU_PROCESS_PROBE_FAILED` and the resolve refuses `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED` (inferred from `src/paper1/nvidia_campaign.py:2690-2700`; **to confirm in the dry-run**). That would stop the DEV part of S5. | A test-side `nvidia-smi` stub on `PATH` for the resolve step only (answers: no compute app, `memory.used` 0), so the production probe code path runs end to end with a faked answer; plus one negative probe **without** the stub first, which must refuse `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED` and write no record. Also confirm in the dry-run whether the L4 post-failure checks inside `collect` reach the same probe on Linux. |
| G-f | The spool post-check `t9_post_checks.m1_spool` reads the pilot campaign only (read, `tests/t3_fake_vllm/t9_post_checks.py:218-235`, `:297`). | S7 below pulls and verifies the R2 campaigns' spools. |

How each gap was closed (round-19 ruling B.1):

- **G-a.** `tests/test_in_image_suite.py::test_the_v4_t9_scripts_run_every_list_entry_once`: all 20 entries (both sections) equal the pytest calls of the v4 script set, each once. The 2k comparison (16 entries above the marker) is unchanged.
- **G-b.** List line `tests/test_nvidia_preflight_pass2d.py | in_image_vllm` (below the marker), run in S3 with `PAPER1_UPSTREAM_PYTHON=/usr/bin/python3` (the image's `ENV`, `environment/nvidia/Dockerfile:11`, set explicitly because an SSH-started shell does not inherit the container's `ENV`). The "added entries are new files" assertion became "new (file, -k) entries".
- **G-c.** S5 stays a sheet step; its command (S5 row below) is pinned in `run-t9.sh`: `tests/test_in_image_suite.py::test_run_t9_runs_the_sheets_s5_command_once` compares the S5 row's backticked command with the one driver line of `run-t9.sh`.
- **G-d.** `python -m tests.t3_fake_vllm.t9_v4_post_checks runtime-sha` (S6).
- **G-e.** `tests/t9/fake_nvidia_smi/nvidia-smi` and the driver option `--nvidia-smi-stub` (S5a). With it, at the forced stop the driver first runs the negative probe (same `resolve-unconfirmed-stop`, no stub; step `negative-gpu-probe`, checked by `negative-gpu-probe-check`: refused `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED` and no new resolution record, else DEV stops there), then puts the stub first on `PATH` only for the three `resolve-unconfirmed-stop` calls of S5a; every stub call is logged to `/workspace/r2-out/fake-nvidia-smi-calls.log`. Off Linux the option is recorded NOT_RUN (the Mac `resolve-seam` already fakes the GPU answer).
- **G-f.** Pod side: `t9_v4_post_checks spool` over every R2 campaign's spool (S8). Mac side: S7 with the real `mr-mac.sh`.

**L4 checks inside `collect` (ruling B.1, to confirm in the in-container dry-run).** Read, not run: `collect` reaches the GPU probe only through `_recover_after_local_failure` (`src/paper1/nvidia_campaign.py:1350`), which returns before any probe unless the run failed with a reason in `LOCAL_RUN_FAILURE_REASONS` or `CLIENT_TIMEOUT_CONFIRMED_STOP` (`nvidia_runtime.py:4547-4561`); then `_quiescence_probe_set` (`nvidia_campaign.py:1341`) calls the same `_probe_foreign_gpu_pids` as `resolve-unconfirmed-stop` (`collect-tiny` injects no `quiescence_probes`). In R2 run 4 the forced loss ended as an unconfirmed stop (`BUDGET_CEILING_EXCEEDED`, `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`), which is not an L4 reason, so L4 did not probe. On the pod the stub is not on `PATH` during `collect`, so if the loss ends instead as `CLIENT_TIMEOUT_CONFIRMED_STOP` (or any warm-up/drain failure happens), the L4 GPU check fails closed (no `nvidia-smi`) and that campaign stops. **The in-container dry-run must show which shape the loss takes on Linux** (`DEV.unconfirmed-stop` row and the lost run's ledger reason). If it is the confirmed shape, stop and report before the pod: putting the stub on `PATH` for `collect` would be a change to the ruling (stub for S5a only).

## 3. Steps

Basetemp and disk named for every pytest step (§16.1 rule). Every step runs from tmux on the pod unless marked Mac. Port 8000 is used by every fake-engine step, so steps run **serially**. Order puts the new, higher-risk parts (S4–S8) before the long 2k chain (S9) so that a hard-cap stop still leaves the new evidence.

| # | Step | What it shows (must-show item) | Basetemp / disk | Expected | Source of the time |
|---|---|---|---|---|---|
| S0 | Mac: dry-run of S1–S12 in the image container; bundle (`git archive` of tests, analysis, configs, scripts at `T9_COMMIT`), SHA-256, build receipt | renting rule | — | not billed | 2k dry-run |
| S1 | Create the pod after the researcher's "go" with the price of the day; P2b: C3 `nofile` hard ≥ 2304, vCPU, RAM, disk, `findmnt /workspace`, release SHA equals the bundle's `b248208d…` | P2b | — | 0.1 h | 2k P2b–P5 18:55–19:00 |
| S2 | P3 copy bundle + SHA; P4 weights (two pinned revisions) + `prepare-assets --require-full-weights`; P5 `lag_probe` | P3–P5 | — | 0.3 h | 2k: weights 18 s, prepare-assets 64 s; margin for download |
| S3 | Linux-only short tests: pass2d probe `-k` set (4 tests) and `in_image_vllm` (2 tests, G-b, `PAPER1_UPSTREAM_PYTHON=/usr/bin/python3`), `test_lifecycle_server_stop` + `test_signal_controlled_stop` `-k` set (incl. `holding_the_port`) | item 7 (seven of the 10 skips) | `in_image_vllm` `/root/t3-tmp-s3`, unit set `/root/t3-tmp-s3u` (container); probe tests `/workspace/t3-tmp-probe` (they probe `/workspace` on purpose) | 0.1 h | G1 durations: lifecycle 22 s, signal 5 s |
| S4 | D4/D3 suite (11 files) + the three below-marker files (`test_t3_final_qualify_v4.py` with `--gate`, `test_q44_replacement_installed_layout.py`, `test_v4_final_collect_model_freeze.py`) | item 1 | D4/D3: **`/root/t3-tmp-d4`** (container; five tests carry `basetemp_disk("local")`); the three below-marker files: `/workspace/t3-tmp-s4` (volume disk: they run init, preflight and qualify like S5; accepted by ruling B.4, to confirm in the container dry-run). `s4-new.log` starts with the basetemp line and `findmnt`/`df` of `/workspace` (ruling B.4) | 0.8 h | 2k D4 29 min; G1 `test_t3_final_qualify_v4` 1 052 s |
| S5 | **R2 three-campaign chain on the fake engine**: `python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /workspace/r2 /workspace/r2-out --all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario --nvidia-smi-stub --rehearse-dev` (the run-4 command plus the G-e stub option and the DEV rehearsal, S5r; pinned in `run-t9.sh` with `/workspace/t3-venv/bin/python`; closing auth now default on, `rehearsal_three_campaigns.py:470`, `:302-309`) through FINAL `closing-check`, stop-owned, **FINAL export** and verify | item 2; item 6 (D6 path) | `/workspace` (campaign root on the volume disk, as the preflight requires) | **4.5 h** | R2 run 4 pod order 14 317 s + 555 s ≈ 4.1 h on the Mac; + 10 % |
| S5a | inside S5 at the DEV stall (driver steps): `stop-owned-at-stop` → **`negative-gpu-probe` without the stub** + `negative-gpu-probe-check` (must refuse `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED`, no record written; else DEV stops) → `resolve-unconfirmed-stop --operator …` **with the stub** (`tests/t9/fake_nvidia_smi` first on `PATH`) on real `/proc` and real port probe → `l4-checks` → `probe-resolve-again` (with the stub) refuses `ALREADY_RESOLVED` → `collect-resume` (**no stub**) → `probe-resolve-after-resume` (with the stub) refuses `NOTHING_TO_RESOLVE` → `loss-check` | item 6 | as S5 | in S5 | R2 run 4 D6 |
| S5r | inside S5, between DEV `freeze` and DEV `collect` (round-20 ruling C.0 (a) 4; operator sheet `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md` section D.1): `rehearsal-hash-before` (DEV tree) → `rehearsal-init` (`init-campaign --rehearsal --from-frozen`, root `/workspace/rehearsal`, code-fixed) → `rehearsal-collect` (no `--spool-dir`: a rehearsal is exempt and writes nothing into DEV's spool; cap per the signed rehearsal-cap record of 2026-12-15, 18 600 s / 11.5 USD; the code cap applies) → `rehearsal-stop-owned` → `rehearsal-verify` → `rehearsal-export` (`/workspace/rehearsal/exports/dev-rehearsal-001`) → `rehearsal-verify-copy` (pod, `~/paper1-results/rehearsal/dev-rehearsal-001`) → `rehearsal-check` (pilot 2's C8R criterion, item 9) | item 9 | `/workspace/rehearsal` (beside the 2k chain's pilot rehearsal of S9, which uses `nvidia-campaign-v4-pilot` and `exports/rehearsal-001`) | **0.15 h** (inside S5, on top of S5's 4.5 h) | container dry-run 2026-12-16 (`docs/evidence/t9-v4-container-dryrun-2026-12-16/`): S5r 390.4 s and 391 s in two runs (amd64 emulated on the Mac; `rehearsal-collect` 383.7 s, the 3 FAMILY_FIRST base runs, no L7 runs because the driver's DEV freeze has no timing prior); x 1.12 (2k: pod 14 398 s / emulated container 12 840 s for the 2k chain suite; another workload, used only as an upper bound here) = 437 s; 0.15 h covers both 390 s and 437 s |
| S6 | Post-check (G-d): for DEV, DEV-3B, FINAL (and top-up) read `qualification/preflight-report.json` `evidence_sha256` and each capacity report's `runtime_sha256`; print them; call `compare_preflight_stable_fields` on the payloads | item 3 | reads S5 output | 0.05 h | inferred |
| S7 | Spool (`t9-mac.sh s7`): after `run-t9.sh` touches `/workspace/R2_DONE` (and links `/workspace/spool` to the driver's spools, the rental's remote path), the Mac copies the R2 exports, then runs the **real** `docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh` with a **separate `HOME`** (`$T9_DIR/s7-home`, ruling B.5; its `.ssh/id_rsa` is a link to the real key) per campaign, `MR_CAMPAIGN_ID` = DEV, DEV-3B, top-up, FINAL: `collect-start`, `spool-pull` (real `rsync --bwlimit`, `nice`, ingest, pull log), `verify-spool` against the export archive and its sums; one `stop-after-run` token write on DEV's finished spool and a read-back (no run affected); then touches `/workspace/S7_DONE`. The pod waits for `S7_DONE` at most 30 min before S9 (F1: no Mac SSH during S9's preflights) | item 5 | Mac `$T9_DIR/s7-home/paper1-results/spool/<campaign>` (never the rental's `~/paper1-results/spool`) | 0.2 h | inferred; 2k copy at 10 MB/s |
| S8 | Session states, admission defects, spools (pod): `t9_v4_post_checks session-states` on the driver's `session-status.jsonl` (counts per status, last row per campaign; pass = no `UNSEALED` session in a COMPLETE run; counts compared with run 4 and printed), `admission_check.sh` (`admission_evidence_defects` 0, rc 0) on DEV, DEV-3B, top-up, FINAL exports, `t9_v4_post_checks spool` (G-f) | item 4, item 5 | reads S5 output | 0.05 h | R2 run 4 |
| S9 | The 2k chain and the three estimate scenarios under `--gate` (`test_t3_rental_day_chain.py`, `test_estimate_v4_chain_scenarios.py`) | item 1; item 7 (three of the 10 skips) | `/workspace/t3-tmp` (volume disk) | **4.0 h** | 2k main pytest 3 h 59 min 58 s |
| S10 | `after-t9.sh`: post-checks (pilot campaign), T6 server-stop tally, replicate diffs, `t9_d4_extract.py`, prompt scan, pack, `PACKED`; 60-min copy wait then `kill 1` | M6 | `/workspace` | 0.2 h | 2k wrap-up 42 s + pack |
| S11 | Mac: copy, SHA match, `COPIED`; verify-copy of every R2 export and the pilot rehearsal export (`RELEASE-OK`, 104 files) | M7 | Mac | 0.2 h (billed while the pod waits) | 2k |
| S12 | Delete the pod. **Pre-authorization pending the researcher's "đồng ý"** (ruling B.6, the reviewer advises it): delete when all three hold — (1) the evidence bundle is copied to the Mac and its SHA-256 matched (`copy`: "SHA MATCH; COPIED touched"); (2) every R2 export (and the pilot rehearsal export) passed verify-copy (`mac-steps`: five `verify-copy … rc=0`); (3) the list of copied files is printed (`copied-files.txt`). `t9-mac.sh delete-check` prints the three and "DELETE CONDITIONS MET". The pod is also deleted at the hard cap (§3.1). Without the pre-authorization: the researcher's word each time. Read back 404 | — | — | — | — |
| S13 | Mac, pod already deleted (`t9-mac.sh s13`): the R2 Mac side to `evaluate` on the copied exports with **the operator sheet's command lines after item 68** (`b849cf9`): `python -m tests.t3_fake_vllm.mac_side_sheet` reads every `python -m analysis.*` line of `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md`, as Mac rerun 2 did (`docs/evidence/three-campaign-rehearsal-2026-12-15-mac-rerun-2/`), including the production **schedule-hashes** command (C.3). `--expected-asset-manifest-sha256` = the SHA-256 that the FINAL copy's `manifest/export-inventory.json` records for `workload/manifest.json` (reviewer round-20 ruling B.1; never re-hashed, never the descriptor's `bd3443db…`, which refuses C10): the runner reads that entry (`final_workload_manifest_sha256`) and stops before any step when it is missing | item 2 tail | Mac (`$T9_DIR/s13-home`) | not billed (≈ 25 min) | R2 run 4 Mac rerun 2 |

### 3.1 Expected time, cost and cap

| | Hours | USD at 1.31 effective |
|---|---|---|
| S1–S11 (pod exists) | 0.1 + 0.3 + 0.1 + 0.8 + 4.5 + **0.15 (S5r)** + 0.05 + 0.2 + 0.05 + 4.0 + 0.2 + 0.2 = **10.65 h** (10.5 h before S5r was added, reviewer round-23 C.4) | **≈ 13.95 USD** |
| Checkpoint (go on if logs advance) | 12 h | ≈ 15.7 |
| **Hard cap** (1.5 × expected, rounded; L8.1 basis; 1.5 × 10.65 = 15.98) | **16 h from pod RUNNING** | **≈ 21.0 USD** |

- At the hard cap `after-t9.sh` packs and stops the container (`kill 1`), as in 2k. Never restart a stage over the cap; the result is INCONCLUSIVE (§13 rule, memory "no restart rule").
- **Just before "go" (ruling B item 10):** re-read the pod price and the balance, then `t9-mac.sh go-check <USD/h> <balance>`: it prints the expected cost (S1–S11 10.5 h + S5r 0.15 h = 10.65 h, reviewer round-23 C.4) and the hard cap at the price of the day (restated, with a line saying so, when the price differs from 1.28 USD/h; storage 0.03 USD/h added as in the 1.31 effective rate) and stops (rc 3) when the balance is below the cap. Nothing is created before this is printed.
- Balance: **TO BE READ** before the "go". After pilot 2 the memory note gives a lagged figure only; the T9 needs at least the cap (21 USD) above whatever floor the researcher keeps for the main rental. Not decided here.
- **Whole S5 in the container dry-run (2026-12-16):** 16 921 s = 4.70 h emulated, rc 0, S5r included (390 s); without S5r 4.59 h, against the sheet's 4.5 h (run 4 on the Mac 14 872 s + 10 %). If the 2k pod/container ratio (1.12) held for S5, S5 would take about 5.1 h on the pod plus S5r, expected about 11.3 h and 1.5 x = 16.9 h above the 16 h cap. The 2k ratio comes from another chain (pytest suite, estimate profile), so this is not adopted here; the go-check prints 10.65 h. Reviewer decides whether S5 is re-estimated (open question in the dry-run README).
- The S5 time is a Mac figure; the CPU pod's fake-engine ceiling was lower in 2k (205 req/s at 1 024 tokens, M2) than the Mac probe of run 4 (242.7 req/s). The `scenario` profile is service-time bound (1 000 ms base), so I expect a small effect (inferred). **TO BE MEASURED** at S5.

## 4. Must-show items and pass criteria

1. **In-image test suite** (S3, S4, S9): every listed file passes, not skipped, with the basetemp named; below-marker files included; G-b's two tests pass with `PAPER1_UPSTREAM_PYTHON` set. A D4 failure on the container disk is a finding (no rerun; reviewer decides).
2. **Three-campaign chain to the end of FINAL export on the fake engine** (S5): every step of the R2 order PASSES (or refuses exactly as designed: DEV collect `CAMPAIGN_NOT_COMPLETE` at the planned stall), FINAL `qualify --model`, `collect --model` 7B then 3B, `closing-check` PASS with its authorization, `stop-owned`, export, verify-copy PASS. **Fast profile:** `--service-profile scenario` (`FAKE_VLLM_BASE_MS=1000`, `FAKE_VLLM_PER_TOKEN_MS=0.4`) and `--all-planned-runs` at the tiny sizes are allowed — they are the run-4 settings the reviewer accepted (round 17); the estimate profile cost 88 % of collect time in warm-up (run 2). The full-size run tables are not exercised (no source asks for it).
3. **`runtime_sha256` differs per campaign while stable fields are equal** (S6). The check is `compare_preflight_stable_fields` (`src/paper1/nvidia_calibration.py:2561`), over the 21 `PREFLIGHT_STABLE_FIELDS` (`:2489-2495`); it is called by `v4_calibration_provenance_check` (`src/paper1/nvidia_commands.py:7984`, comparison at `:8065`) at the DEV-3B and FINAL calibration steps, and the copy's `evidence_sha256` must equal the capacity report's `runtime_sha256` (`environment/nvidia/prepare-operator-inputs.py:523-525`, `:633-634`). Pass: S5's `source-preflights` and `freeze` steps PASS; S6 prints pairwise-different `evidence_sha256` for DEV, DEV-3B, FINAL, top-up and `differing == ()`. On the pod the per-capture fields are partly real (free disk, sockets) and partly seam answers (GPU temperature, `nvidia-smi`; read, `tests/t3_fake_vllm/preflight_seam.py:32`, `:68-72`); `host_cpu`, `vcpu_count`, `ram_total_gb` are real.
4. **Sealed sessions and session-state counts** (S8). **Pass criterion (ruling B item 9): no `UNSEALED` session in any COMPLETE run**, and `admission_evidence_defects` 0 on every export (batch plan item 54 (3)). Expected counts as run 4 (printed and compared, not a pass condition): DEV `{SEALED: 43, SESSION_NOT_RECORDED: 1}` (the lost run), DEV-3B `{SEALED: 20}`, top-up `{SEALED: 1}`, FINAL `{FINAL_NOT_OPENED: 58}`.
5. **Spool** (S7, S8): `verify-spool` status `SPOOL_VERIFIED` against each export; every terminal run has a unit; **one `_close` unit per `collect` command** (corrected 2026-12-15: every collect writes one when it ends, also a refused one; run 4's spools have DEV 2 = collect + collect-resume, DEV-3B 1, top-up 1, FINAL 2 = one per model block; the pod-side check counts the collect rows of `outcomes.jsonl`). **Expected `_close` units, stated beforehand (ruling B.3), for the S5 command: DEV 2 (collect + collect-resume), DEV-3B 1, top-up 1, FINAL 2 (one per model block)**; the S8 check passes only when `_close` units = collect commands = this count (`t9_v4_post_checks.EXPECTED_CLOSE_UNITS`); the DEV rehearsal (S5r) has no spool and adds none; the bandwidth-limited pull and the ingest log as in the rental; no FINAL unit content opened (only hashes).
6. **Forced unconfirmed stop resolved on real `/proc`** (S5a): unconfirmed stop `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST` on the first measured request of the planned OPEN-DEV SELECTION run; negative probe refuses `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED` without the stub; with the stub, resolve PASS with `lock_released`, `no_process_references_campaign` (real `/proc` scan), `vllm_port_closed` (real) all true and `no_gpu_compute_process` true from the stub; `ALREADY_RESOLVED` then `NOTHING_TO_RESOLVE`; `loss-check` PASS; FEWER_SELECTION_RUNS carried later in the Mac-side fit (S13).
7. **The 10 tests skipped on the Mac at G1** — mapped in §5.
8. **What still does not run for real on a CPU pod** — §6.
9. **DEV rehearsal** (S5r; round-20 ruling C.0 (a) 4-5; pass criterion as pilot 2's C8R): `rehearsal-check` PASS = init wrote `"rehearsal": true` and the `REHEARSAL_NOT_EVIDENCE` marker; collect rc 0; stop-owned, verify and export rc 0 with a `-REHEARSAL.tar`; verify-copy `COPY_VERIFIED`; no unconfirmed stop in the rehearsal ledger; the DEV directory unchanged (tree hash before = after). A cap stop (`BUDGET_CEILING_EXCEEDED`) is INCONCLUSIVE (never rerun); anything else is NO_GO; both stop DEV in the driver, as the operator stops and asks. Not covered at T9: the Mac rows of C8R6-C8R8 (report and diagnostics with `--rehearsal`, the C8R8 table); no rehearsal number is compared with any threshold.

## 5. The 10 Mac skips at G1, with reasons (read from the G1 JUnit files) and the T9 step

The `-rs` rerun (`scratchpad/g1/skips/partA.log`) had not finished when this was written; the ids and reasons below come from the G1 run-2 JUnit files (`out-run2/part2.xml`, `serial.xml`), which carry the skip message for each test.

| # | Test id | Skip reason (G1) | T9 step |
|---|---|---|---|
| 1 | `tests/test_lifecycle_server_stop.py::test_the_vllm_holding_the_port_is_found_without_a_registry` | port owners are read from /proc (Linux) | S3 (after-T9 `-k holding_the_port`) |
| 2 | `tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py::test_estimate_replicates_disagree_when_replicate_2_is_slower` | post-qualify stages run on Linux only (macOS sleep overshoot) | S9 |
| 3 | `…::test_estimate_stops_on_a_check_probe_timeout` | same | S9 |
| 4 | `tests/test_nvidia_preflight_pass2d.py::test_real_linux_default_mounts_source_is_readable` | needs a real Linux /proc | S3 (`-k default_mounts`) |
| 5 | `…::test_real_linux_workspace_disk_probe_returns_a_number` | needs a real Linux /proc (and a mounted `/workspace`) | S3 (`-k workspace_disk_probe`) |
| 6 | `…::test_real_linux_listening_sockets_probe_parses_this_host` | needs a real Linux /proc | S3 (`-k listening_sockets`) |
| 7 | `…::test_real_linux_cgroup_cpu_accounting_reads_this_host` | needs a real Linux /proc | S3 (`-k cgroup_cpu_accounting`) |
| 8 | `…::test_in_image_vllm_source_exposes_the_pinned_kv_metric` | needs the image's upstream Python with vLLM | S3, **only after G-b** (not in the list today) |
| 9 | `…::test_in_image_vllm_request_logging_is_off_by_default` | same | S3, **only after G-b** |
| 10 | `tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux` | post-qualify stages run on Linux only | S9 |

The third scenario of S9 (`test_estimate_unresolved_on_a_forced_error_rate`) ran on the Mac at G1 (not a skip).

## 6. What still does not run for real on a CPU pod

| Check | On the CPU pod | First real run |
|---|---|---|
| GPU compute-process probe (U2 item 3, L4 check) via `nvidia-smi` | faked: stub answer (S5a) or fails closed without it | main rental A100, only if a run fails or an unconfirmed stop happens; ran once on an A100 in rental 1 with the earlier code (P1 §8 item 2) |
| GPU identity in preflight (`gpu_name`, `gpu_uuid`, driver, CUDA, memory, MIG, temperature) | seam answers (`preflight_seam.FAKED_ON_LINUX`) | main rental C2/C5 |
| `vllm --help=all` flags hash | seam answer | main rental preflight |
| Real vLLM 0.25.0 serving, the admission patch on a real engine, KV metric values, CUDA graphs, model load and warm-up times | fake engine only (S3 checks only the vLLM **source** text, G-b) | main rental (pilot 2 ran image 2k, not this code) |
| Real service times, capacity λ̂, estimator ETA, L6 shares at main size | fake-engine values | main rental `estimate`/`freeze` (P1 §3.4 item 5) |
| A100 SXM storage path and the pilot-2 storage condition N7 | volume disk on a CPU host (same type as planned, different host) | main rental C4b |
| Billing, balance reads, low-balance e-mail, top-ups | not exercised (operator, Mac) | main rental |
| Full-size run tables and attempt budgets (`--all-planned-runs` keeps tiny sizes) | tiny | main rental |
| Host change / requalification (R4.12 records) | not exercised | only on a pod loss |
| Replacement campaign path | not reachable with this harness (P1 §7 item 1); only the Q44 installed-layout test (S4) | never expected |
| Mac-side analysis on real data (Gap 1/6B at main size, S11) | not on the pod at all | Task 16 and after DEV |

## 7. Stop rules during T9

- Any refusal outside the designed ones in S5 → that campaign stops (the driver goes on only where the signed order allows it, as in run 4); reported, no rerun on the pod.
- D4 failure on the container disk → no rerun; reviewer decides (§16 rule).
- Checkpoint 12 h: continue if logs advance; hard cap 16 h; never restart.
- Mac SSH reads only between preflights (F1), as 2k M8.

## 8. Evidence to keep

`docs/evidence/t9-v4-<date>/`: README with M-items, `t9-evidence.tgz` + SHA, R2 `outcomes.jsonl`, `session-status.jsonl`, `admission-defects.jsonl`, the resolution record, the S6 output, spool receipts, JUnit files, timings per step, the bill read after deletion (first read lags).

### 8.1 README template of the T9 bundle (fill in after the run)

```
# T9 on the v4 image (release b248208d…), <date>
Engineering evidence on a CPU pod with the fake vLLM engine: not NVIDIA evidence, not a scientific result.
- Pod: <class>, <vCPU>/<RAM>, <data center>; price <USD/h> (go-check output); RUNNING <utc> -> deleted <utc>; bill <USD> (read <utc>; first read lags).
- Bundle: T9_COMMIT <hash>, t3-tests.tgz <sha256>, build receipt <sha256>; scripts docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts/ (p6 SHA-256 lines).
- THE GPU ANSWER IS FAKE. The pod has no GPU. In S5a the GPU compute-process check of resolve-unconfirmed-stop read a
  FAKE nvidia-smi (tests/t9/fake_nvidia_smi: no compute process, 0 MiB). The process scan (/proc) and the port probe
  were real. The negative probe without the stub refused GPU_COMPUTE_PROCESS_OR_PROBE_FAILED: <row>. Stub calls: <n>
  (fake-nvidia-smi-calls.log). GPU identity fields of every preflight are seam answers (preflight_seam.FAKED_ON_LINUX).
- Verdict per must-show item 1-9 (§4), with the step rc files (t3-evidence/rc).
- What did not run for real: §6 table.
```

## 9. Open questions for the reviewer

**Answered by the round-19 ruling B (2026-12-15):** 1 accepted (G-e conditions applied, §2.1); 2 accepted; 3 dropped; 4 accepted; 5 real `mr-mac.sh` with a separate `HOME`; 6 the reviewer advises pre-authorization on three conditions, the researcher decides in the "đồng ý" reply (S12); 7 noted. The original questions follow.


1. G-b/G-c/G-d/G-e/G-f fixes (test code and list only): approve before the bundle is cut. G-e changes what "real /proc" means for item 6: the `/proc` scan and the port probe are real, the GPU answer is a stub either way.
2. Is `--service-profile scenario` with `--all-planned-runs` at tiny sizes acceptable for item 2, as at run 4?
3. Drop the 2k step 1 (network vs container ceiling) at this T9, since no network volume is used?
4. Order: new parts (S4–S8) before the 2k chain (S9) — accept?
5. S7 uses `mr-mac.sh` against the T9 pod; its `MR_SPOOL_LOCAL` is `$HOME/paper1-results/spool/<campaign>`, the same path the rental will use. Run it with a separate `HOME` or a copy, so T9 units never mix with rental units.
6. Deleting the T9 pod after the SHA-matched copy: researcher's word each time, or pre-authorized for T9 (2k: researcher's word)?
7. If T9 forces a change to a file that is both in the release and in the analysis hash (`nvidia_campaign.py`, `nvidia_raw_evidence.py`, `vllm_admission.py`), the cost is a release re-sync, a new image and T9 again, then Task 16 (batch plan `:356`).
