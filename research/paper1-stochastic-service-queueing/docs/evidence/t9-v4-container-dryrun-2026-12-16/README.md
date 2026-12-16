# Container dry-run of T9 step S5 (with S5r) in the release image on the Mac, 2026-12-16

**Verdict: PASS (S5r and the whole S5).** This is reviewer round-23 C.1 (batch plan `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md`, "Round-23 ruling").

S5r passed in the image container on the fake engine:
- DEV init → freeze → `rehearsal-check` PASS;
- `rehearsal-check` facts all true: init, marker, collect, stop_owned, verify, export, archive, verify_copy, copy_verified, dev_unchanged; no cap stop; no unsafe unconfirmed stop.

The whole S5 command then ran to FINAL export and verify-copy:
- rc 0 in 16 921 s;
- every refusal is a designed one (below).

The read-only post-checks S6 and S8 were run on its output and PASS.

Two defects were found in the **test-side R2 driver**. Either one would have stopped S5 on the T9 pod:
- Both are fixed in `7295293` and `b605065`.
- Neither touches a release file: the 104 files of `environment/nvidia/release.json` are unchanged, and so is the image.
- `src/paper1/nvidia_rehearsal.py` showed no defect (C.3 not triggered).

This is engineering evidence only (guardrail 8): amd64 emulated on an arm64 Mac, faked hardware, fake engine. It is not T9.

## Image, release, container

**Image:** `paper1-nvidia-harness:0.1.0`, built from release cut `833f431`.
- Local index `sha256:273f5359…`, whose only linux/amd64 manifest is **`sha256:8cfe7a89b2a7307590e4ddb4be8ed771ec9e6fbd11d78c08ee74faa6b7745c7f`**. That equals the receipt's `oci_manifest_digest` / `built_image_digest`.
- Image id (receipt) `sha256:ed906b2b922f…`.
- Receipt: `release-build-receipt.json` here (copied byte-identically from the build worktree's `dist/nvidia-release/`, SHA-256 `a4af76c7…`, commit `3ced703`).

**Release:** `b248208d21737a5d…`, build_code `2553b120…`.
- In-container `sha256sum /opt/paper1/environment/nvidia/release.json` equals the bundle's: `pod/p2b-c3-hardware.txt`, "RELEASE MATCHES THE BUNDLE".
- The real image-identity probe returned `verified_receipt_and_baked_release`: all 104 file digests match, and build_code was recomputed equal.

**Container:**
```
docker run -d --platform linux/amd64 --name p1-t9v4-dryrun-20261216c \
  -v ~/paper1-builds/t9-v4-container-dryrun-2026-12-16/ws:/workspace \
  -v ~/paper1-builds/t9-v4-container-dryrun-2026-12-16/marker-file:/paper1-local-runner:ro \
  -v ~/paper1-builds/assets-b248208d:/Users/quangtuan/paper1-builds/assets-b248208d:ro \
  paper1-nvidia-harness:0.1.0
```
- **No port published to the host** (brief; host port 8000 may be held by another app).
- The Mac steps reach the container through `scripts/ssh-shim`. It is put first on `PATH` for `t9-mac.sh`, and turns `ssh_pod` into `docker exec` with an SSH-like environment (`env -i`, no image `ENV`), so the r20 `t9-mac.sh` ran unchanged.
- Docker VM: 10 vCPU, 7.75 GiB.
- `/workspace` is a bind mount of the Mac's SSD (`fakeowner`).
- The container was stopped and removed by id at the end. Containers of every attempt are listed in `mac/containers-history.txt`.

## What ran (commands)

| Step | How | Result |
|---|---|---|
| bundle | `t9-mac.sh bundle`, `T9_COMMIT=b605065`, `T9_BUILD_RECEIPT=docs/evidence/t9-v4-container-dryrun-2026-12-16/release-build-receipt.json` | archive `740d2817…` (`mac/bundle.sha256`) |
| p2b | `t9-mac.sh p2b` (shim) | nofile 1 048 576; release matches; 0 RUNPOD markers; marker file present; no `nvidia-smi` |
| p3 | `t9-mac.sh p3` (shim) | SHA OK for both files; `t3-venv` with pytest 9.1.1 (network on for `uv pip install`, as on the pod) |
| p4 | **not run** | see "Deviations" |
| S5 (+S5a, S5r) | `scripts/s5-dryrun.sh` | rc 0, 16 921 s |
| S6, S8 | `scripts/s6-s8-dryrun.sh` | all rc 0, PASS |

`s5-dryrun.sh`:
- **The S5 block is copied verbatim by `sed` from the r20 `run-t9.sh`.** It was checked identical; it contains the pinned S5 command.
- Its preamble consists of `run-t9.sh`'s own lines (faked-hardware switch, `T3_PROJECT_ROOT`, `PYTHONPATH`, `PYTHONDONTWRITEBYTECODE`), plus one added line: `T3_ASSET_ROOT`.

`s6-s8-dryrun.sh`: the S6/S8 block of `run-t9.sh`, also copied verbatim.

Not run (round-23 B.3, brief):
- S3, S4 and S9 (test suites);
- S7 (Mac spool pull);
- S10–S13.

## Real vs faked

**Real (production commands in their own processes):**
- init, preflight (real image-identity probe, real `/proc`, real port probe), qualify, estimate, freeze;
- rehearsal init/collect/stop-owned/verify/export/verify-copy;
- collect, stop-owned, `resolve-unconfirmed-stop`, closing-check, export, verify-copy;
- the S6 and S8 checks.

**Faked:**
- the engine (T3 fake vLLM, `scenario` profile `FAKE_VLLM_BASE_MS=1000`, `FAKE_VLLM_PER_TOKEN_MS=0.4`);
- GPU probes (seam);
- vCPU/RAM/disk: `T3_LOCAL_FAKE_HARDWARE=1`, because both `/paper1-local-runner` and `/workspace/T9_LOCAL_DRYRUN` exist. `pod/t3-env.txt` shows the switch on; on the pod it must read `<unset>`;
- `nvidia-smi` for S5a. This is the stub `tests/t9/fake_nvidia_smi`, called 2 times (`r2/fake-nvidia-smi-calls.log`).

**Tiny run sizes** (`--all-planned-runs`, the run-4 settings).

## Deviations from the pod procedure (recorded)

1. **p4 not run; asset root mounted.**
   - With 27 GB free, `prepare-assets --require-full-weights` would copy 20 GB of weights into `/workspace`, leaving about 7 GB, then S5 output (≈ 5 GB), which is below the 5 GB stop line.
   - Instead, the Mac's prepared asset root of the same release (`~/paper1-builds/assets-b248208d`, `FULL_WEIGHTS_READY`; its receipt names that absolute path) was mounted read-only at its own path, with `T3_ASSET_ROOT` set to it.
   - The read-only mount showed that S5 writes nothing into the asset root.
   - Consequently `hf download` and `prepare-assets` in the image are not exercised here. They were in the 2k dry-run and T9; the release changed since.
2. **docker exec instead of SSH** (no published port). The environment is SSH-like (`env -i`). This is what exposed defect 2.
3. **The receipt is committed in this bundle** (`3ced703`) so that `t9-mac.sh bundle` could take `T9_BUILD_RECEIPT` from git. The image build of 833f431 has no build-evidence folder in the repo.
4. **The marker was a directory in attempt 1** (my setup error). The seam refused it (`no local-runner marker`: it must be a file). Fixed by mounting a file.

## Attempts

| # | Bundle commit | Outcome | Cause |
|---|---|---|---|
| 1 | `3ced703` | DEV preflight REFUSED in 0.6 s | marker mounted as a directory (setup error) |
| 2 | `3ced703` | DEV preflight REFUSED `IMAGE_DIGEST_MISMATCH, CONTAINER_RUNTIME_IDENTITY_MISMATCH` | **defect 1** |
| 3 | `7295293` | **S5r PASS** (391 s); then the driver crashed at DEV collect with `RELEASE_ROOT_NOT_FOUND` | **defect 2** |
| 4 | `b605065` | **S5 rc 0, S5r PASS (390.4 s)**; S6/S8 PASS | — |

Outcome files of attempts 1–3 and attempt 3's driver log are in `earlier-attempts/`. Each attempt ran in a fresh `/workspace` set aside after it; attempts 3 and 4 also ran in fresh containers.

## Defects found (test side; no release file)

**Defect 1: the preflight seam fakes the image identity on Linux.** (`tests/t3_fake_vllm/rehearsal_three_campaigns.py`, `preflight_seam_main`)
- *Cause:*
  - On Linux the seam answered the `image_digest` probes with `mac_probes.IMAGE_IDENTITY`, which is the 2d digest `33814d21…`. That was written for the older 2k container, which had no `/workspace/release-build-receipt.json`.
  - With p3's receipt in place (as on the pod), production compares that answer with the receipt (`8cfe7a89…`) and refuses (`nvidia_qualification.py:2225-2235`). **The T9 pod would have stopped at DEV preflight.**
- *Fix `7295293`:* on Linux the seam leaves the identity probes to the production code, as `tests/t3_fake_vllm/preflight_seam.py:106` (2k chain) does. The Mac branch is unchanged.
- *Test:* `tests/test_t3_fake_hardware_per_campaign.py::test_the_rehearsal_seam_on_linux_leaves_the_image_identity_to_the_real_probe`.

**Defect 2: the driver's own process has no `PAPER1_RELEASE_ROOT`.**
- *Cause:*
  - `run-t9.sh` runs from an SSH-started shell that has not sourced `session.env` (the sheet's G-b note).
  - The driver's subprocesses get `session.env` through `chain_env`, but its in-process calls do not. `first_replaceable_dev_run` → `nvidia_replacement._dev_run_table_order` → `release_root()` raised `RELEASE_ROOT_NOT_FOUND`.
  - The replacement and top-up selections are also in-process.
  - **The T9 pod would have stopped right after S5r.**
- *Fix `b605065`:* `adopt_release_root`. The driver takes the value from its steps' env when its own environment lacks it, and never overrides one already set. `run-t9.sh` is unchanged.
- *Test:* `tests/test_rehearsal_installed_layout_env.py::test_the_driver_process_adopts_the_steps_release_root_when_its_shell_lacks_it`.

**Observation, not fixed (release file `src/paper1/nvidia_commands.py`, not `nvidia_rehearsal.py`):**
- The rehearsal collect printed `REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs`. For DEV (FAMILY_FIRST) it used **3** base runs, so the message text is wrong for DEV.
- It is cosmetic (stderr only; selection is correct).
- Fixing it changes a release file: re-sync, G1 and rebuild. It is listed for the reviewer.

## Outcome per step (attempt 4; `r2/outcomes.jsonl`, `mac/outcomes-summary.txt`)

**Every row is PASS except these, which are all designed:**
- DEV `collect` REFUSED `CAMPAIGN_NOT_COMPLETE` (the planned stall);
- `negative-gpu-probe` REFUSED `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED` (no stub; must refuse);
- `probe-resolve-again` REFUSED `ALREADY_RESOLVED`;
- `collect-resume` REFUSED `CAMPAIGN_NOT_COMPLETE` (the lost run stays PARTIAL, item 50 (b); as in run 4);
- `probe-resolve-after-resume` REFUSED `NOTHING_TO_RESOLVE`;
- the replacement and the pre-FINAL gate are NOT_RUN, as in run 4.

FINAL `closing-check` PASS (578 s; closing authorization default on). In run 4 it refused `AUTH_IS_NONE` and needed the resume.

**Loss shape (ruling B.1 question of sheet §2.1):**
- The lost run `…OPEN-DEV-RHO040-NATURAL_EOS-seed47` ended as an **unconfirmed stop** (`CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`; `r2/1.json`), as in run 4. It is not the confirmed `CLIENT_TIMEOUT_CONFIRMED_STOP` shape.
- So the L4 probe inside `collect` was not reached, and the stub stays S5a-only.
- Resolution checks: no GPU compute process (stub), port 8000 closed, no process references the campaign, lock released.

**S5r** (DEV rehearsal), from freeze end 01:39:04Z:

| Step | Wall (s) |
|---|---|
| rehearsal-hash-before | 0.8 |
| rehearsal-init | 1.3 |
| rehearsal-collect | 383.7 |
| rehearsal-stop-owned | 0.6 |
| rehearsal-verify | 0.6 |
| rehearsal-export | 2.0 |
| rehearsal-verify-copy | 1.4 |
| rehearsal-check | 0.0 |
| **Total** | **390.4** (attempt 3: 390.9) |

- Rehearsal runs: 3, all COMPLETE. These are the FAMILY_FIRST base runs: CL-MIX1 K16, E1 P03, OPEN-DEV RHO075, at reduced targets.
- **The L7 extras were not added**, because the driver's DEV freeze carries no timing prior (`REHEARSAL_L7_NOT_APPLIED`). The main rental's DEV rehearsal (6 runs with the pilot-2 prior) is therefore **not** exercised end to end here; its selection is covered only by unit tests.

**S6:**
- `evidence_sha256` differs per campaign: DEV `3654481a…`, DEV-3B `1b2af85e…`, top-up `5483c55a…`, FINAL `d8ce49f1…`.
- Every capacity report and source-preflight copy matches its source.
- Stable-field comparison `differing: []`, `host_change: False`. PASS.

**S8 session states:**

| Campaign | Sessions |
|---|---|
| DEV | SEALED 43, SESSION_NOT_RECORDED 1 |
| DEV-3B | SEALED 20 |
| top-up | SEALED 1 |
| FINAL | FINAL_NOT_OPENED 58 |

- All are "as run 4: True". No UNSEALED session in a COMPLETE run. PASS.

**S8 admission:** `admission_evidence_defects: 0` on all four exports.

**S8 spool:**

| Campaign | Units | `_close` units | Collect commands |
|---|---|---|---|
| DEV | 46 | 2 | 2 |
| DEV-3B | 21 | 1 | 1 |
| top-up | 2 | 1 | 1 |
| FINAL | 60 | 2 | 2 |

- All `SPOOL_VERIFIED`, and every `_close` count equals the expected count. PASS.

## Timings (emulated amd64 on the Mac; the A100/CPU pod will differ)

- **Whole S5: 16 921 s = 4.70 h**, from 01:02:01Z to 05:44:01Z.
  - R2 run 4 on the Mac (no S5r, closing needed a resume): 14 317 s + 555 s = 14 872 s.
  - Excluding S5r: 16 531 s = 4.59 h.
- Per stage, container vs run 4 (s):

| Stage | Container | Run 4 |
|---|---|---|
| DEV qualify | 960 | 825 |
| DEV estimate | 1 023 | 980 |
| DEV collect | 3 107 | 3 068 |
| DEV-3B collect | 1 506 | 1 467 |
| FINAL qualify | 1 352 | 1 026 |
| FINAL sealed collect 7B | 1 742 | 1 684 |
| FINAL sealed collect 3B | 490 | 435 |
| freeze steps (each) | ≈ 107 | ≈ 54 |

  Collect is wall-clock bound (≈ +2–4 %). The CPU-bound steps (qualify, freeze, candidate) are +15–100 %.
- **S5r: 390.4 s.**
- **Sheet entry (C.4): S5r = 0.15 h** on top of S5's 4.5 h. This covers 390 s as measured and 437 s at the 2k pod/container ratio of 1.12 (2k chain suite: pod 14 398 s / emulated 12 840 s).
  - Expected time becomes **10.65 h (≈ 13.95 USD at 1.31 USD/h)**.
  - Hard cap stays 16 h (1.5 × 10.65 = 15.98).
  - `t9-mac.sh go-check` prints `expected 10.65 h (S1-S11 10.50 h + S5r DEV rehearsal 0.15 h) x 1.31 = 13.95 USD; hard cap 16 h x 1.31 = 20.96 USD`.
- **Open:** if the 1.12 ratio held for S5 too, S5 alone would be ≈ 5.1 h on the pod. Expected would then be ≈ 11.3 h, and 1.5 × = 16.9 h exceeds the 16 h cap. Not adopted without the reviewer (sheet §3.1 note).

## Files

| Path | What |
|---|---|
| `release-build-receipt.json` | build receipt of the image |
| `mac/` | bundle SHA-256, tests commit, release SHA-256, disk before, containers, outcome summary |
| `pod/` | p2b, p3, rc files, stamps, `t3-env.txt`, `s5-driver.log` (26 KB) |
| `r2/` | outcomes, session status, stub calls, rehearsal init / verify-copy facts, service profile, unconfirmed-stop resolution `1.json`, S6/S8 outputs |
| `scripts/` | `s5-dryrun.sh`, `s6-s8-dryrun.sh`, `ssh-shim` |
| `earlier-attempts/` | outcomes of attempts 1–3, attempt 3 driver log |

Kept on the Mac (not committed), under `~/paper1-builds/t9-v4-container-dryrun-2026-12-16/`:
- `ws/` (campaigns 4.4 GB, rehearsal 440 MB);
- `attempt1..3/`;
- `attempt4-container-root/` (rehearsal export copy);
- `attempt4-r2-logs.tgz`, SHA-256 `0535b2db2ac68842d912e148d0816fc77b3edf92dd2b18f609b128958de34b33` (per-step logs of attempt 4, 96 files).

Disk: 27 GB free before, 20 GB after.

## Not covered here (T9 on the pod must show)

- Native amd64 timing (S5, S5r).
- `hf download` + `prepare-assets` in this image (p4).
- The real SSH session and tmux.
- S3, S4, S9 (the test suites); S7 spool pull; S10–S13; the hard-cap path.
- The 6-run DEV rehearsal with L7 extras.
- Pod creation and the image pull: the image is not pushed.
