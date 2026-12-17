# T9 on the v4 main-rental image (release 67d562f3, 12-block qualify, since 2026-12-17; was b248208d, and 7038d171 before the re-sync of 2026-12-15): sheet (Paper 1, 2026-12-15)

**Status:** DRAFT, for the reviewer (round-18 ruling item 7 (b), batch plan `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md:513`). Accepted as the basis by the reviewer's round-19 ruling B (batch plan, "Round-19 ruling"); the answers to §9 and the four additions (B items 8-10, pod deletion) are applied below (2026-12-15, round-19 C.2). The script set is written (§2) and dry-run on the Mac as far as possible without docker (§2.2). **Round 20 (2026-12-15, reviewer round-20 ruling B.1, B.3, B.4, C.0 (a) 4):** the script set is now `docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts/` (§2), S5 runs the DEV rehearsal (`--rehearse-dev`, S5r), S4's log names its basetemp, item 5 states the expected `_close` count per campaign, and S13's schedule-hashes digest is confirmed (B.1). Not approved for running. Nothing here is run: no pod, no image build, no push. The image build and T9 are billable and each waits for the researcher's explicit yes (batch plan `:502`).

**Order (accepted, batch plan `:374`):** G1 (PASS on `3d6b8de`) → image build → **T9 (this sheet)** → Plan D Task 16 → main rental.

**Basis.** The earlier T9 sheets (CPU-pod sheet `docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md` §8–§16, §16.1), the T9 on image 2k (`docs/evidence/t9-2k-2026-12-01/README.md`, commit `094be13`, cost 6.71 USD), its dry-run and scripts (`docs/evidence/t9-2k-dryrun-2026-11-30/scripts/`), the R2 run 4 three-campaign rehearsal on the Mac (`docs/evidence/three-campaign-rehearsal-2026-12-15/README.md`), the pinned in-image list (`tests/in_image_suite.txt`) and the G1 JUnit files (skip reasons, durations).

**Labels.** "Read" = verified by reading the named file and line. "Inferred" = my reading, not run. Times and costs are planning figures, not measurements (CLAUDE.md guardrail 8); fake-engine results are engineering evidence only.

## 1. Pod, rate, disk

| Item | Value | Source |
|---|---|---|
| Pod class | Runpod `cpu3g`, 32 vCPU / 128 GB, Secure | as T9 on 2k (README table "Pod") |
| Hourly rate assumed | **1.28 USD/h** compute; **1.31 USD/h effective** incl. storage (6.71 USD over 5.14 h, 18:52:30 → about 00:01) | T9-2k README "Pod" and "Cost" rows; **not re-queried** (rule of this task). Read again at the "go" |
| Fallback class | smaller class only if P2b shows ≥ 16 effective vCPU and ≥ 64 GB; else delete at once and report. **Corrected 2026-12-16 (attempt 1): the RAM rule is the preflight's `min_ram_gb = 64` (`configs/nvidia-campaign-v4-*.toml`) against the cgroup RAM in GiB; a "64 GB" class gives 59.6 GiB and is refused (`INSUFFICIENT_HOST_CPU_OR_RAM`). Use `cpu3g` 32 (128 GB) only** | CPU-pod sheet §16 "Pod class"; attempt-1 evidence |
| Disk | ~~no network volume; a 200 GB pod volume disk at `/workspace`~~ **Corrected 2026-12-16 (attempt 1):** a CPU pod cannot have a pod volume disk (Runpod v2: persistent mounts are disallowed on CPU pods; the template's mount is ignored), and the preflight requires `/workspace` to be a persistent mount (`nvidia_qualification.py:490-546`, `WORKSPACE_DISK_PROBE_FAILED` on the container overlay). So, as on 2k: a **200 GB STANDARD network volume at `/workspace`** in the pod's data center, deleted with the pod. D4/D3 basetemps stay on the container disk (`/root/...`) | Runpod create-pod schema; attempt-1 evidence |
| Why no network volume (change from 2k) | the main rental has none, so T9 mirrors its storage; it also removes the fuse write time that caused the five 2k D4 failures (2k README M5; K1–K5 `647d1c0`) | inferred |
| Consequence | the pod is terminated with its data at deletion: nothing is deleted before the Mac copy is SHA-matched (as 2k M7) | 2k README M7 |

The 2k network-volume comparison (2k step 1, M1/M2) is **dropped** (round-19 ruling B.3).

## 2. Script set and in-image test list

- **The test list is defined by `tests/in_image_suite.txt`** (read). Format: one pytest file per line, optional `| <-k expression>`. `tests/test_in_image_suite.py` checks the entries **above** the marker line against the 2026-11-30 scripts (files and `-k` filters) and refuses any listed file that runs git. Entries **below** the marker ("added after the 2026-11-30 T9 scripts", ruling 2026-12-10 Q44/Q46) are not compared with any script (read, `tests/in_image_suite.txt` header and marker).
- Above the marker (16 entries): the 11 D4/D3 files, `test_t3_rental_day_chain.py` and `t3_fake_vllm/test_estimate_v4_chain_scenarios.py` (`--gate`), the after-T9 unit tests (two files, `-k "signal_mid_command or sigkill or holding_the_port or handler_raises"`), and the pass2d probe tests (`-k "cgroup_cpu_accounting or workspace_disk_probe or listening_sockets or default_mounts"`).
- Below the marker (3 entries, **new since 2026-11-30, in the list**): `tests/test_t3_final_qualify_v4.py`, `tests/test_q44_replacement_installed_layout.py`, `tests/test_v4_final_collect_model_freeze.py`.
- **Script set of round 20 (the one T9 runs):** `docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts/`, a copy of the round-19 set below placed beside it, because that set is the evidence of its Mac dry-run (`docs/evidence/t9-v4-dryrun-2026-12-15/mac-dryrun/`) and is not edited. Changes, all in `run-t9.sh` (the other files differ only in their own folder path): S4 writes the basetemp and the disk of the three below-marker files at the head of `s4-new.log` (ruling B.4); S5 adds `--rehearse-dev` (ruling C.0 (a) 4); the S8 spool check (`t9_v4_post_checks spool`) compares `_close` units with the expected count of item 5 (ruling B.3). The release check of `t9-mac.sh bundle` greps `b248208d` since the re-sync after the signed rehearsal-cap record (2026-12-15; was `7038d171`). **Round 33 C (2026-12-17):** the round-26 set's `t9-mac.sh bundle` (`docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/`, the set T9 runs) greps `67d562f3` (the 12-block release); the round-20 set is evidence and keeps `b248208d`.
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
| S1 | Create the pod after the researcher's "go" with the price of the day; P2b: C3 `nofile` hard ≥ 2304, vCPU, RAM, disk, `findmnt /workspace`, release SHA equals the bundle's `67d562f3…` (round 33 C, 2026-12-17: the 12-block release cut `dd90185`; was `b248208d…`). **Template (round-25 finding, added round 26):** the pod is created from a new Runpod template `paper1-harness-v4` whose image is the digest `tuanquang1811/paper1-nvidia-harness@sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01` (never the tag `0.1.0`; round 33 C, 2026-12-17: the OCI manifest of the image built on `dd90185`, local image id `f3d26c9e3171`, build receipt `docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/release-build-receipt.json`; **pushed 2026-12-17 12:48Z, registry digest equal** (`docs/evidence/pass-v4-push-2026-12-17-12blocks/PUSH.md`); was `8cfe7a89…` of release `b248208d`), other fields as `w2dkxotzfs`: registry credential `cmwo2l1xq000r9p2rpezodu4d`, 80 GB container disk, 200 GB volume at `/workspace`, port `22/tcp`, `PUBLIC_KEY` secret, private. **Created 2026-12-17: template `mtqg07i5m1` `paper1-harness-v4-12blk`, read back, image field is the digest** (`uqi81i3e8t` is the old image; do not use) | P2b | — | 0.1 h | 2k P2b–P5 18:55–19:00 |
| S2 | P3 copy bundle + SHA; P4 weights (two pinned revisions) + `prepare-assets --require-full-weights`; P5 `lag_probe` | P3–P5 | — | 0.3 h | 2k: weights 18 s, prepare-assets 64 s; margin for download |
| S3 | Linux-only short tests: pass2d probe `-k` set (4 tests) and `in_image_vllm` (2 tests, G-b, `PAPER1_UPSTREAM_PYTHON=/usr/bin/python3`), `test_lifecycle_server_stop` + `test_signal_controlled_stop` `-k` set (incl. `holding_the_port`) | item 7 (seven of the 10 skips) | `in_image_vllm` `/root/t3-tmp-s3`, unit set `/root/t3-tmp-s3u` (container); probe tests `/workspace/t3-tmp-probe` (they probe `/workspace` on purpose) | 0.1 h | G1 durations: lifecycle 22 s, signal 5 s |
| S4 | D4/D3 suite (11 files) + the three below-marker files (`test_t3_final_qualify_v4.py` with `--gate`, `test_q44_replacement_installed_layout.py`, `test_v4_final_collect_model_freeze.py`) | item 1 | D4/D3: **`/root/t3-tmp-d4`** (container; five tests carry `basetemp_disk("local")`); the three below-marker files: `/workspace/t3-tmp-s4` (volume disk: they run init, preflight and qualify like S5; accepted by ruling B.4, to confirm in the container dry-run). `s4-new.log` starts with the basetemp line and `findmnt`/`df` of `/workspace` (ruling B.4) | **1.12 h** (round 33 C; was 0.8 h) | 2k D4 29 min; G1 `test_t3_final_qualify_v4` 1 052 s at 6 blocks, **2 066.7 s at 12 blocks** (G1 2026-12-17, serial part, against 1 047.1 s in the previous G1): + 1 019.6 s × 1.12 = + 0.32 h |
| S5 | **R2 three-campaign chain on the fake engine**: `python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /workspace/r2 /workspace/r2-out --all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario --nvidia-smi-stub --rehearse-dev` (the run-4 command plus the G-e stub option and the DEV rehearsal, S5r; pinned in `run-t9.sh` with `/workspace/t3-venv/bin/python`; closing auth now default on, `rehearsal_three_campaigns.py:470`, `:302-309`) through FINAL `closing-check`, stop-owned, **FINAL export** and verify | item 2; item 6 (D6 path) | `/workspace` (campaign root on the volume disk, as the preflight requires) | **6.65 h** (round 33 C, 12-block qualify; was 5.14 h, round 24 D; before that 4.5 h) | container dry-run 2026-12-16 without S5r 16 531 s × 1.12 (2k pod/container ratio) = 18 515 s (reviewer round-24 ruling D); was: R2 run 4 pod order 14 317 s + 555 s ≈ 4.1 h on the Mac + 10 % |
| S5a | inside S5 at the DEV stall (driver steps): `stop-owned-at-stop` → **`negative-gpu-probe` without the stub** + `negative-gpu-probe-check` (must refuse `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED`, no record written; else DEV stops) → `resolve-unconfirmed-stop --operator …` **with the stub** (`tests/t9/fake_nvidia_smi` first on `PATH`) on real `/proc` and real port probe → `l4-checks` → `probe-resolve-again` (with the stub) refuses `ALREADY_RESOLVED` → `collect-resume` (**no stub**) → `probe-resolve-after-resume` (with the stub) refuses `NOTHING_TO_RESOLVE` → `loss-check` | item 6 | as S5 | in S5 | R2 run 4 D6 |
| S5r | inside S5, between DEV `freeze` and DEV `collect` (round-20 ruling C.0 (a) 4; operator sheet `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md` section D.1): `rehearsal-hash-before` (DEV tree) → `rehearsal-init` (`init-campaign --rehearsal --from-frozen`, root `/workspace/rehearsal`, code-fixed) → `rehearsal-collect` (no `--spool-dir`: a rehearsal is exempt and writes nothing into DEV's spool; cap per the signed rehearsal-cap record of 2026-12-15, 18 600 s / 11.5 USD; the code cap applies) → `rehearsal-stop-owned` → `rehearsal-verify` → `rehearsal-export` (`/workspace/rehearsal/exports/dev-rehearsal-001`) → `rehearsal-verify-copy` (pod, `~/paper1-results/rehearsal/dev-rehearsal-001`) → `rehearsal-check` (pilot 2's C8R criterion, item 9) | item 9 | `/workspace/rehearsal` (beside the 2k chain's pilot rehearsal of S9, which uses `nvidia-campaign-v4-pilot` and `exports/rehearsal-001`) | **0.34 h** (inside S5, on top of S5's 6.65 h; round 33 C re-measured 1 095.2 s on the 12-block image, × 1.12 = 0.34 h; round 24 D; was 0.15 h) | container dry-run 2026-12-16 (`docs/evidence/t9-v4-container-dryrun-2026-12-16/`): S5r 390.4 s and 391 s in two runs (amd64 emulated on the Mac; `rehearsal-collect` 383.7 s, the 3 FAMILY_FIRST base runs, no L7 runs because the driver's DEV freeze has no timing prior); x 1.12 (2k: pod 14 398 s / emulated container 12 840 s for the 2k chain suite; another workload, used only as an upper bound here) = 437 s; 0.15 h covers both 390 s and 437 s |
| S6 | Post-check (G-d): for DEV, DEV-3B, FINAL (and top-up) read `qualification/preflight-report.json` `evidence_sha256` and each capacity report's `runtime_sha256`; print them; call `compare_preflight_stable_fields` on the payloads | item 3 | reads S5 output | 0.05 h | inferred |
| S7 | Spool (`t9-mac.sh s7`): after `run-t9.sh` touches `/workspace/R2_DONE` (and links `/workspace/spool` to the driver's spools, the rental's remote path), the Mac copies the R2 exports, then runs the **real** `docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh` with a **separate `HOME`** (`$T9_DIR/s7-home`, ruling B.5; its `.ssh/id_rsa` is a link to the real key) per campaign, `MR_CAMPAIGN_ID` = DEV, DEV-3B, top-up, FINAL: `collect-start`, `spool-pull` (real `rsync --bwlimit`, `nice`, ingest, pull log), `verify-spool` against the export archive and its sums; one `stop-after-run` token write on DEV's finished spool and a read-back (no run affected); then touches `/workspace/S7_DONE`. The pod waits for `S7_DONE` at most 30 min before S9 (F1: no Mac SSH during S9's preflights) | item 5 | Mac `$T9_DIR/s7-home/paper1-results/spool/<campaign>` (never the rental's `~/paper1-results/spool`) | 0.2 h | inferred; 2k copy at 10 MB/s |
| S8 | Session states, admission defects, spools (pod): `t9_v4_post_checks session-states` on the driver's `session-status.jsonl` (counts per status, last row per campaign; pass = no `UNSEALED` session in a COMPLETE run; counts compared with run 4 and printed), `admission_check.sh` (`admission_evidence_defects` 0, rc 0) on DEV, DEV-3B, top-up, FINAL exports, `t9_v4_post_checks spool` (G-f) | item 4, item 5 | reads S5 output | 0.05 h | R2 run 4 |
| S9 | **Mac, in the image container (round 26; not billed; was a pod step of 4.0 h):** the 2k chain and the three estimate scenarios under `--gate` (`test_t3_rental_day_chain.py`, `test_estimate_v4_chain_scenarios.py`), the round-20 command unchanged, run by `s9-container.sh` (`t9-mac.sh s9`) in a container of the local image `paper1-nvidia-harness:0.1.0` (round 33 C: index `f3d26c9e…`, amd64 manifest `084c5cc5…`, release `67d562f3`; was index `273f5359…`, manifest `8cfe7a89…`; **S9 has not been run on the new image yet**) with `/workspace` bind-mounted from the Mac, the local-runner marker and `T9_LOCAL_DRYRUN` (faked vCPU/RAM/disk answers), the Mac's asset root of the release mounted read-only (`T3_ASSET_ROOT`), no host port published; then the checks of S9's output (pilot post-checks, T6 tally, replicate diffs, D4 extraction; were S10 on the pod). **Must pass before Task 16.** A defect in a release file: stop and report (no fix, no re-sync, no rebuild) | item 1; item 7 (three of the 10 skips) | `/workspace/t3-tmp` of the container (Mac SSD bind mount), named in `s9-basetemp.log` | not billed (Mac); was **4.0 h** on the pod | 2k main pytest 3 h 59 min 58 s on the pod; 2k chain suite 12 840 s emulated in the container |
| S10 | `after-t9.sh`: prompt scan, pack, `PACKED` (round 26: the pilot post-checks, T6 server-stop tally, replicate diffs and `t9_d4_extract.py` read S9's output and moved to `s9-container.sh`); 60-min copy wait then `kill 1` | M6 | `/workspace` | 0.2 h | 2k wrap-up 42 s + pack |
| S11 | Mac: copy, SHA match, `COPIED`; verify-copy of every R2 export (`RELEASE-OK`, 104 files; round 26: the pilot rehearsal export is S9's, made in the Mac container, was also verified here) | M7 | Mac | 0.2 h (billed while the pod waits) | 2k |
| S12 | Delete the pod. **Pre-authorization pending the researcher's "đồng ý"** (ruling B.6, the reviewer advises it): delete when all three hold — (1) the evidence bundle is copied to the Mac and its SHA-256 matched (`copy`: "SHA MATCH; COPIED touched"); (2) every R2 export passed verify-copy (`mac-steps`: four `verify-copy … rc=0`; round 26, was five with the pilot rehearsal export of S9); (3) the list of copied files is printed (`copied-files.txt`). `t9-mac.sh delete-check` prints the three and "DELETE CONDITIONS MET". The pod is also deleted at the hard cap (§3.1). Without the pre-authorization: the researcher's word each time. Read back 404 | — | — | — | — |
| S13 | Mac, pod already deleted (`t9-mac.sh s13`): the R2 Mac side to `evaluate` on the copied exports with **the operator sheet's command lines after item 68** (`b849cf9`): `python -m tests.t3_fake_vllm.mac_side_sheet` reads every `python -m analysis.*` line of `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md`, as Mac rerun 2 did (`docs/evidence/three-campaign-rehearsal-2026-12-15-mac-rerun-2/`), including the production **schedule-hashes** command (C.3). `--expected-asset-manifest-sha256` = the SHA-256 that the FINAL copy's `manifest/export-inventory.json` records for `workload/manifest.json` (reviewer round-20 ruling B.1; never re-hashed, never the descriptor's `bd3443db…`, which refuses C10): the runner reads that entry (`final_workload_manifest_sha256`) and stops before any step when it is missing | item 2 tail | Mac (`$T9_DIR/s13-home`) | not billed (≈ 25 min) | R2 run 4 Mac rerun 2 |

### 3.1 Expected time, cost and cap

| | Hours | USD at 1.31 effective |
|---|---|---|
| S1–S8, S10–S11 (pod exists; round 26: S9 on the Mac) | 0.1 + 0.3 + 0.1 + **1.12 (S4)** + **6.65 (S5)** + **0.34 (S5r, 6-run set)** + 0.05 + 0.2 + 0.05 + 0.2 + 0.2 = **9.31 h** (round 33 C, 12-block qualify, 2026-12-17; was 7.48 h; round 26: 11.48 − 4.0 (S9); was 11.48 h with S9 on the pod, reviewer round-24 ruling D; before that 10.65 h with S5 4.5 h and the 3-run S5r 0.15 h, round 23 C.4) | **≈ 12.20 USD** (was ≈ 9.80; before that ≈ 15.04) |
| Checkpoint (go on if logs advance) | 10 h (expected rounded up to the hour; round 33 C; was 8 h, before that 12 h) | ≈ 13.1 |
| **Hard cap** (reviewer round-24 ruling D: 1.5 × expected, rounded up to the hour; round 33 C: 1.5 × 9.31 = 13.97) | **14 h from pod RUNNING** (round 33 C, 12-block qualify; was 12 h in round 26 = 1.5 × 7.48 rounded up; 18 h = 1.5 × 11.48 rounded up; before that 16 h) | **≈ 18.3 USD** (was ≈ 15.7; before that ≈ 23.6) |

- At the hard cap `after-t9.sh` packs and stops the container (`kill 1`), as in 2k. Never restart a stage over the cap; the result is INCONCLUSIVE (§13 rule, memory "no restart rule").
- **Just before "go" (ruling B item 10):** re-read the pod price and the balance, then `t9-mac.sh go-check <USD/h> <balance>`: it prints the expected cost (S1–S8, S10–S11 without S5 2.32 h + S5 6.65 h + S5r 0.34 h = 9.31 h; round 33 C, 12-block qualify; was 2.00 + 5.14 + 0.34 = 7.48 h in round 26, S9 on the Mac; before that S1–S11 without S5 6.00 h, 11.48 h, reviewer round-24 ruling D), the hard cap (14 h; was 12 h, before that 18 h) and the balance needed (at least the cap) at the price of the day (restated, with a line saying so, when the price differs from 1.28 USD/h; storage 0.03 USD/h added as in the 1.31 effective rate) and stops (rc 3) when the balance is below the cap. Nothing is created before this is printed.
- Balance: **TO BE READ** before the "go". After pilot 2 the memory note gives a lagged figure only; the T9 needs at least the cap (≈ 18.3 USD at 1.31 USD/h with the 14 h cap, round 33 C; was ≈ 15.7 with 12 h, ≈ 23.6 with 18 h) above whatever floor the researcher keeps for the main rental. Not decided here.
- **Round 24 D (2026-12-16):** the reviewer ruled the cap = 1.5 × expected rounded up to the hour, with S5 = container time × 1.12 and S5r measured with the 6-run set (DEV freeze with the pilot-2 timing prior). S5 without S5r: 16 531 s × 1.12 = 5.14 h. S5r: 1 096.6 s in the container (`docs/evidence/t9-v4-container-dryrun-2026-12-16-6run/`; 6 runs, `l7_applied` true; `rehearsal-collect` 1 088.3 s), × 1.12 = 1 228 s = 0.34 h (the 1.12 factor applied to S5r too, the conservative reading; without it 0.30 h and the cap is the same 18 h). Expected 11.48 h; 1.5 × 11.48 = 17.22 → **18 h**, within the 18 h the reviewer accepted. The researcher's "go" names this cap.
- **Round 33 C (2026-12-17, release `67d562f3`, 12-block qualify):** container dry run on the new image (`docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/`, DEV init → freeze → S5r, 6-run set). DEV qualify **1 884.1 s** (was 959.6 s in the 2026-12-16 S5 and 962.0 s in the 6-run run; ratio 1.963): 144 overhead rows (72 per model, 36 per cell, blocks 0–11), 134 fake-engine server starts. Estimate 1 025.9 s, candidate-main 70.8 s, freeze 109.2 s (unchanged within 1 %). S5r **1 095.2 s** (was 1 096.6 s). The whole S5 was **not** re-run: S5 without S5r is re-estimated as 16 531 s + 0.963 × 5 043.4 s (the sum of all seven qualify steps of the 2026-12-16 S5: DEV, DEV-3B, top-up, top-up `--model`, FINAL, FINAL `--model` × 2; scaling the `--model` qualifies too is the conservative reading) = 21 390 s × 1.12 = **6.65 h**. S4 grows by the G1 increase of `test_t3_final_qualify_v4` (1 047.1 s → 2 066.7 s, serial part) × 1.12 = + 0.32 h → 1.12 h. Expected **9.31 h**; 1.5 × 9.31 = 13.97 → **14 h** cap (within the 18 h the reviewer accepted). `t9-mac.sh go-check` prints both (`expected 9.31 h (… 2.32 h + S5 6.65 h + S5r DEV rehearsal 0.34 h …) x 1.31 = 12.20 USD; hard cap 14 h x 1.31 = 18.34 USD`). S9 (Mac, not billed) also runs qualify and will take longer; it has not been run on the new image.
- **Whole S5 in the container dry-run (2026-12-16):** 16 921 s = 4.70 h emulated, rc 0, S5r included (390 s); without S5r 4.59 h, against the sheet's 4.5 h (run 4 on the Mac 14 872 s + 10 %). If the 2k pod/container ratio (1.12) held for S5, S5 would take about 5.1 h on the pod plus S5r, expected about 11.3 h and 1.5 x = 16.9 h above the 16 h cap. The 2k ratio comes from another chain (pytest suite, estimate profile), so this is not adopted here; the go-check printed 10.65 h. Reviewer decides whether S5 is re-estimated (open question in the dry-run README). *Superseded by round 24 D (the item above): S5 is re-estimated with the 1.12 ratio and the cap is 18 h.*
- The S5 time is a Mac figure; the CPU pod's fake-engine ceiling was lower in 2k (205 req/s at 1 024 tokens, M2) than the Mac probe of run 4 (242.7 req/s). The `scenario` profile is service-time bound (1 000 ms base), so I expect a small effect (inferred). **TO BE MEASURED** at S5.

### 3.2 Reduced T9 (reviewer round 35 A)

**Scope (round 35 A, B; replaces round 34 E for image `084c5cc5`, release `67d562f3`).** The reviewer checked
`git diff 833f431..dd90185 -- src configs environment analysis`: only `environment/nvidia/release.json` and
`src/paper1/nvidia_qualification.py` changed between the image of T9 attempt 2 (`8cfe7a89…`, release `b248208d`) and
this image. So T9 on this image is **reduced**: the preparation and environment checks, the in-image suite, and the
DEV chain to `rehearsal-check`; the other checks keep the evidence of T9 attempt 2 (table in the README template
below). Script set: **`docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts/`** (`t9-mac-reduced.sh`, `run-t9-reduced.sh`,
`t9_reduced_dev.py`, `t9_reduced_checks.py`), a reduced mode beside the full one; the round-26 set is not edited and its
`after-t9.sh` (pack, 60-min copy wait, `kill 1`) and its `p2b`–`p5` steps are used as they are. Dry run in the image
container on the Mac: `docs/evidence/t9-v4-reduced-dryrun-2026-12-17/`. Pod, template `mtqg07i5m1` (image by digest),
`cpu3g` 32 vCPU / 128 GB and the 200 GB network volume at `/workspace`: as §1 and S1. The pod is created only after the
researcher's "go", with the price and balance read at that moment (`t9-mac-reduced.sh go-check <USD/h> <balance>`).

| # | Step (reduced) | Command | Expected |
|---|---|---|---|
| R0 | Mac: bundle at `T9_COMMIT` (both script sets), go-check | `t9-mac-reduced.sh bundle`, `go-check` | not billed |
| R1 | create the pod after "go"; P2b | `t9-mac-reduced.sh p2b` (= full `p2b`) | 0.1 h |
| R2 | P3 copy + SHA + venv; P4 weights + `prepare-assets --require-full-weights`; P5 lag probe | `p3`, `p4`, `p5` (= full) | 0.3 h |
| R3 | S3 (as the full run) | `p6` starts `run-t9-reduced.sh` + round-26 `after-t9.sh <cap UTC>` | 0.1 h |
| R4 | S4: D4/D3 (11 files) + the three below-marker files incl. `test_t3_final_qualify_v4.py --gate` (12 blocks), lines verbatim from `run-t9.sh` | in `run-t9-reduced.sh` | 1.12 h (S4 row) |
| R5 | DEV chain: init → preflight → qualify (12 blocks) → estimate → `candidate-main` + `freeze` with the pilot-2 timing prior | `t9_reduced_dev.py` with the full S5's options | **0.98 h** (container: 3 158.3 s in 2026-12-17-12blocks, **3 154.5 s** in the reduced dry run; × 1.12) |
| R5r | S5r: rehearsal init → collect (6-run set) → stop-owned → verify → export → verify-copy → `rehearsal-check` | same driver | **0.34 h** (container: 1 095.2 s, **1 093.4 s** in the reduced dry run; × 1.12) |
| R6 | pod checks: `t9_reduced_checks.py qualify` (QUALIFIED, 144 rows, 72 per model, 36 per cell, blocks 0–11, 134 server starts in the qualify window, qualify wall time and per-model time from the launch-log names) and `rehearsal` (every S5r step PASS, `rehearsal-check` PASS with every fact as required); `rc` last | in `run-t9-reduced.sh` | in R5 |
| R7 | pack (round-26 `after-t9.sh`, unchanged) → `PACKED` | — | 0.2 h (S10) |
| R8 | Mac: `copy` (two archives + the DEV rehearsal export through `ssh cat`, SHA-256 against the pod's sums, copied-file list, `COPIED`); `mac-steps` (RELEASE-OK, descriptor, `verify-copy` of the rehearsal export, report and diagnostics `--rehearsal` (and the report without the flag must refuse, rc 2), `mr-mac.sh host-screen` on the export's and on the pod's DEV qualify report, `t9_reduced_checks.py export`); `delete-check` | `t9-mac-reduced.sh copy`, `mac-steps`, `delete-check` | 0.2 h (S11) |
| R9 | delete the pod under the researcher's authorization in the "go", when the three conditions hold (`delete-check`: SHA match + `COPIED`; the one export passed verify-copy; copied-file list printed); read back 404; delete the network volume | MCP | — |

**Expected, cap.** BASE_H = R1 0.1 + R2 0.3 + R3 0.1 + R4 1.12 + R7 0.2 + R8 0.2 = 2.02 h; plus R5 and R5r from the
container dry run × 1.12 (the round-24 D factor; T9 attempt 2 on the pod was faster than the container in both steps:
DEV qualify 896.7 s vs 959.6 s, rehearsal collect 1 060.3 s vs 1 088.3 s). Expected **3.34 h**; hard cap =
1.5 × expected rounded up to the hour = **6 h from pod RUNNING** (the reviewer accepts at most 6 h). At the cap
`after-t9.sh` packs and stops the container; never restart over the cap (INCONCLUSIVE). go-check prints expected, cap,
price and balance and stops (rc 3) when the balance is below the cap. Reduced dry run in the image container
(2026-12-17, amd64 emulated, `docs/evidence/t9-v4-reduced-dryrun-2026-12-17/`): S3 8 s; S4 3 305 s (D4/D3 586 s,
below-marker files 2 717 s, of which `test_t3_final_qualify_v4` 2 715 s); DEV init → freeze 3 154.5 s (qualify
1 877.1 s: probes 50 s, main7b 913 s, external3b 914 s; estimate 1 026.3 s); S5r 1 093.4 s; pack 2 s. On the Mac
`wc -l` pads its count (copy check fixed to `awk`), and report/diagnostics write only under
`~/paper1-results/rehearsal/` (mac-steps fixed); both found by the dry run. D4 `test_slow_write_does_not_delay_sends`
failed under emulation (send-lag p99 1.26–1.47 ms against the 1.0 ms Linux limit; passed on the pod in T9 attempt 2):
on the pod this is the pass condition "S4 only the results of T9 attempt 2", and a failure there is a finding (no rerun).

**Pass (round 35 A).** S3 and S4 give only the results of T9 attempt 2 (S3 probe 9, vLLM 2, unit 5 passed; D4/D3 112
passed; below-marker 17 passed); `qualify-check` PASS (QUALIFIED, 144 rows, 134 server starts); `rehearsal-check` PASS
with every fact true (`cap_stop`, `unsafe_unconfirmed_stop` false); host-screen `n_blocks` 12 in every cell (verdict is
description only); the real time of every step and of the qualify (per model) recorded (`t3-evidence/*_utc`, JUnit
times, `r2-out/outcomes.jsonl`, `r2/qualify-check.json`).

**B.2 (an export with the 144-row qualify report through verify-copy and the Mac tools).** The DEV rehearsal export
(`/workspace/rehearsal/exports/dev-rehearsal-001/nvidia-campaign-v4-dev-REHEARSAL.tar`) already holds
`qualification/qualification-report.json`, byte-identical to DEV's (`init-campaign --rehearsal --from-frozen` copies the
frozen DEV tree; container dry run 2026-12-17-12blocks: both SHA-256 `7aa5d140…`). So no DEV export step is added. R8
runs on it: `verify-copy` (the archive sums cover the report), `measurement_report_v4` and `diagnostics_v4`
`--rehearsal`, `mr-mac.sh host-screen` (the only `mr-mac.sh` step that reads a qualify report), and
`wp5_attest.abc_check` (G1 (c), the other Mac reader of the report) for both models through `t9_reduced_checks.py
export`, which also checks the SHA-256 against the pod's DEV report.

**S9 is not rerun (round 35 B.5).** S9 (the 2k chain and the estimate scenarios, Mac container) ran on image `8cfe7a89`
(attempt 4, `543c55e`). Its code and the release files it uses are unchanged except the qualify (`nvidia_qualification.py`
and `release.json`); the 12-block qualify is exercised by R4 (`test_t3_final_qualify_v4.py`) and R5.

README template of the reduced T9 bundle (`docs/evidence/t9-v4-reduced-<date>/README.md`; fill in after the run):

```
# Reduced T9 on image 084c5cc5 (release 67d562f3…), <date>
Engineering evidence on a CPU pod with the fake vLLM engine: not NVIDIA evidence, not a scientific result.
- Pod: <class>, <vCPU>/<RAM>, <data center>; price <USD/h> and balance <USD> (go-check output); RUNNING <utc> -> deleted <utc>; bill <USD>.
- Bundle: T9_COMMIT <hash>, t3-tests.tgz <sha256>; scripts docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts/ (p6 SHA-256 lines).
- Real times: every step (stamps, JUnit, outcomes.jsonl wall_s); qualify <s>, main7b <s>, external3b <s> (qualify-check.json).
- Verdict per pass condition of §3.2, with t3-evidence/rc.
- S9 is not rerun: S9's code and the release files it uses are unchanged except the qualify (nvidia_qualification.py,
  release.json; git diff --stat 833f431 dd90185 -- src configs environment analysis); S9 evidence: image 8cfe7a89, attempt 4 (543c55e).
- The GPU answer is fake (the stub is not used in the reduced chain: no forced stop); GPU identity fields are seam answers.
```

Table B.1 (in that README): each check of the full T9 → the image it ran on, and why the evidence of T9 attempt 2
(`docs/evidence/t9-v4-2026-12-16-attempt2/`, image `8cfe7a89`, release `b248208d`, tests commit `a400e53`) still holds.
Release diff `833f431..dd90185` (`src configs environment analysis`): `release.json` (2 lines: `build_code_sha256` and
the digest of `nvidia_qualification.py`) and `nvidia_qualification.py` (+46/−37, every hunk in the overhead gate,
`run_qualification`, the qualify fixtures, `run_runtime_qualification` and `run_live_qualification_probes`: 6 → 12
blocks, the schedule, the df 11 t value, the 144/36/10-of-12 counts; the preflight (`:490-830`) and the GPU probe
`_probe_foreign_gpu_pids` are not touched). Test side since `a400e53`: `chain.with_run_ids` (S9 only), the fake vLLM
server's stop-path log guard (`95a45e1`), `TIMING_PRIOR_CAMPAIGNS` += DEV-3B (`bcd82c3`), Mac scripts (`mr-mac.sh`
host-screen, requalify, delete-check; `mr_checks.py` l6-cap, delete-check).

| Check of the full T9 | Image | Why the old evidence holds / note |
|---|---|---|
| P2b–P5 (C3, hardware, release SHA, bundle, weights, prepare-assets, lag) | **084c5cc5** (R1–R2) | rerun |
| S3 probe / vLLM source / unit sets | **084c5cc5** (R3) | rerun |
| S4 D4/D3 + three below-marker files (incl. 12-block FINAL qualify) | **084c5cc5** (R4) | rerun |
| S5 DEV init → freeze (12-block qualify), S5r, rehearsal-check | **084c5cc5** (R5, R5r) | rerun |
| S5 DEV collect, forced unconfirmed stop, negative probe, resolve with the stub, `ALREADY_RESOLVED`, `NOTHING_TO_RESOLVE`, loss-check (S5a) | 8cfe7a89 | collect, campaign, runtime, resolve code unchanged; the GPU probe in `nvidia_qualification.py` is outside every hunk |
| S5 DEV-3B (calibration copy, qualify, estimate, freeze, collect) | 8cfe7a89 | qualify is the same `run_qualification` as DEV's (12 blocks run in R5); the rest unchanged. **Gap:** DEV-3B freeze with the pilot-2 timing prior (test driver change `bcd82c3`, after attempt 2) has run on no image; it is the same `freeze --timing-prior` path as DEV's (R5) |
| S5 top-up, FINAL qualify / `qualify --model` / `collect --model` / closing-check / export / verify-copy | 8cfe7a89 (FINAL qualify at 12 blocks: R4 `test_t3_final_qualify_v4.py`) | campaign, export, closing code unchanged |
| S6 `runtime_sha256` per campaign, stable fields | 8cfe7a89 | preflight code and `compare_preflight_stable_fields` unchanged |
| S7 spool pull with the real `mr-mac.sh` (collect-start, spool-pull, verify-spool, stop-after-run) | 8cfe7a89 | spool code unchanged; those `mr-mac.sh` steps unchanged (only new steps added) |
| S8 session states, admission defects, spools | 8cfe7a89 | session, admission, spool code unchanged |
| S9 2k chain + estimate scenarios (Mac container) | 8cfe7a89 (attempt 4, `543c55e`) | **not rerun (B.5)**; only the qualify changed, run in R4 and R5 |
| S10–S12 pack, copy, verify-copy, delete | **084c5cc5** (R7–R9, one export: the DEV rehearsal's) | the four R2 exports' verify-copy: 8cfe7a89 |
| host-screen on the qualify report | **084c5cc5** (R8; also the 2026-12-17 container dry run) | new check (round 30 B.2) |

## 4. Must-show items and pass criteria

1. **In-image test suite** (S3, S4 on the pod; S9 in the image container on the Mac, round 26): every listed file passes, not skipped, with the basetemp named; below-marker files included; G-b's two tests pass with `PAPER1_UPSTREAM_PYTHON` set. A D4 failure on the container disk is a finding (no rerun; reviewer decides).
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
| 2 | `tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py::test_estimate_replicates_disagree_when_replicate_2_is_slower` | post-qualify stages run on Linux only (macOS sleep overshoot) | S9 (Mac image container, Linux amd64 emulated; round 26) |
| 3 | `…::test_estimate_stops_on_a_check_probe_timeout` | same | S9 (Mac image container, Linux amd64 emulated; round 26) |
| 4 | `tests/test_nvidia_preflight_pass2d.py::test_real_linux_default_mounts_source_is_readable` | needs a real Linux /proc | S3 (`-k default_mounts`) |
| 5 | `…::test_real_linux_workspace_disk_probe_returns_a_number` | needs a real Linux /proc (and a mounted `/workspace`) | S3 (`-k workspace_disk_probe`) |
| 6 | `…::test_real_linux_listening_sockets_probe_parses_this_host` | needs a real Linux /proc | S3 (`-k listening_sockets`) |
| 7 | `…::test_real_linux_cgroup_cpu_accounting_reads_this_host` | needs a real Linux /proc | S3 (`-k cgroup_cpu_accounting`) |
| 8 | `…::test_in_image_vllm_source_exposes_the_pinned_kv_metric` | needs the image's upstream Python with vLLM | S3, **only after G-b** (not in the list today) |
| 9 | `…::test_in_image_vllm_request_logging_is_off_by_default` | same | S3, **only after G-b** |
| 10 | `tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux` | post-qualify stages run on Linux only | S9 (Mac image container, Linux amd64 emulated; round 26) |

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
| S9 (2k chain, estimate scenarios) on CPU-pod hardware (round 26) | runs in the image container on the Mac: amd64 emulated, vCPU/RAM/disk answers faked (local-runner switch), `/workspace` on the Mac SSD; `/proc` and ports real | main rental (the same code paths at C2-C9) |

## 7. Stop rules during T9

- Any refusal outside the designed ones in S5 → that campaign stops (the driver goes on only where the signed order allows it, as in run 4); reported, no rerun on the pod.
- D4 failure on the container disk → no rerun; reviewer decides (§16 rule).
- Checkpoint 10 h: continue if logs advance; hard cap 14 h (round 33 C, 12-block qualify; was 12 h, round 26; 18 h, round 24 D; before that 16 h); never restart.
- Mac SSH reads only between preflights (F1), as 2k M8.

## 8. Evidence to keep

`docs/evidence/t9-v4-<date>/`: README with M-items, `t9-evidence.tgz` + SHA, R2 `outcomes.jsonl`, `session-status.jsonl`, `admission-defects.jsonl`, the resolution record, the S6 output, spool receipts, JUnit files, timings per step, the bill read after deletion (first read lags).

### 8.1 README template of the T9 bundle (fill in after the run)

```
# T9 on the v4 image (release 67d562f3…), <date>
Engineering evidence on a CPU pod with the fake vLLM engine: not NVIDIA evidence, not a scientific result.
- Pod: <class>, <vCPU>/<RAM>, <data center>; price <USD/h> (go-check output); RUNNING <utc> -> deleted <utc>; bill <USD> (read <utc>; first read lags).
- Bundle: T9_COMMIT <hash>, t3-tests.tgz <sha256>, build receipt <sha256>; scripts docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/ (p6 SHA-256 lines); S9 on the Mac: docs/evidence/t9-v4-s9-container-<date>/.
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

**Round 27 C (2026-12-17).** Two values of the T9 that ran on 2026-12-16 were set by the agent and confirmed by the
reviewer afterwards: the 8 h checkpoint (a sheet row only: continue if the logs advance; no script reads it) and the
delete check counting 4 verify-copies (`t9-mac.sh delete-check`, the four R2 exports). The main rental does not reuse the
4: `mr_checks.py delete-check` derives the expected set from the campaign ledgers (`8a3dbfd`, `8a97bb9`).
