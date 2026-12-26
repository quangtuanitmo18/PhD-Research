# Pass 2e, T3 on a RunPod x86 CPU pod (stages 3–5 and the T9 gate) — sheet for review

Status: ACCEPTED WITH THREE FIXES (review relayed 2026-11-21; fixes applied in §1, §3 and §4 below). Decided on 2026-11-21: on the Mac, T3 stops after qualify,
because macOS `sleep` overshoots by about 10 ms at p99 and the amd64 image under Rosetta by 6.1 ms
(T3 plan §10). Stages 3–5 (estimate → freeze → rehearsal → export → verify-copy → report → reduced
pilot) run on native amd64 Linux, in the pushed pass-2e image, on a CPU pod. Nothing here runs before
the image is built and pushed (T9, separate approvals), and each pod create and delete is a separate
command from the researcher in chat.

## 1. Pod

| Item | Value | Why |
|---|---|---|
| Type | RunPod CPU pod, `cpu3g` (4 GB RAM per vCPU), Secure Cloud | x86 Linux, a real kernel timer |
| Size | **Recommended 32 vCPU / 128 GB (1.28 USD/h)**. The reviewer's 16 vCPU / 64 GB (0.64 USD/h) sits exactly at the thresholds; see "Hardware probes" below | the hardware probes must pass for real, never faked |
| Price | 0.04 USD per vCPU-hour (catalog read 2026-11-21, availability HIGH in EU-RO-1, US-MD-1 and others), plus the volume (negligible) | |
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:<2e digest>` (private), template with the registry auth | the image the A100 will run |
| Disk | **The A100 template layout:** container disk 80 GB plus a 200 GB pod volume mounted at `/workspace` (signed pilot TOML `container_disk_gb = 80`, `persistent_volume_gb = 200`, `configs/nvidia-campaign-v4-pilot.toml:21-22`) | the real preflight disk probe |
| Ports | 22/tcp only, `startSsh` | |
| Cap | **4 h**; 5.2 USD at 32 vCPU (2.6 USD at 16 vCPU). Stop at the cap whatever the state | expected: about 1.5–2 h for T3 plus about 15 min of setup |

**Thresholds the real preflight checks** (none of these probes is faked):

| Probe | Threshold | Where | How it is measured |
|---|---|---|---|
| `free_disk_gb` | ≥ `min_free_disk_gb` = **100 GB** free, on `/workspace` as its own persistent mount (no rootfs fallback) | `src/paper1/nvidia_qualification.py:96` (default; release.json does not override); compared at `:2548-2551`; probe `_probe_free_disk_gb` at `:485` | a 200 GB volume minus the weights (20 GB) and the assets (20 GB) leaves about 160 GB |
| `vcpu` | ≥ `min_vcpu` = **16** | `:97`; compared at `:2553` (`INSUFFICIENT_HOST_CPU_OR_RAM`) | `_probe_linux_vcpu` (`:298`): CPU affinity, then **capped by the cgroup quota/period** (`cpu.max`) |
| `ram_gb` | ≥ `min_ram_gb` = **64.0**, in **GiB** | `:98`; compared at `:2553` | `_probe_linux_ram_gb` (`:191`): MemTotal capped by the cgroup memory limit, divided by 1024³ |

**Hardware probes: why 32 vCPU is recommended.**
- On the A100 pods of stage C, the cgroup quota was about 0.85 × the allocated vCPU (US-MD-1 gave 13.6 for 16; US-WA-1 gave 27.2 for 32). A 16-vCPU CPU pod with the same ratio would read 13.6 and fail `vcpu` for real.
- A "64 GB" limit set in decimal GB is 59.6 GiB and would fail `ram_gb`.
- 32 vCPU / 128 GB clears both with margin. If 16 vCPU is kept, P2b below decides.
## 2. What runs, and what is faked

- The full T3 chain, from `init-campaign` to the reduced pilot, through the image's own entry points:
  `paper1ctl` and `prepare-operator-inputs.py` of the harness venv `/opt/paper1-harness-venv`, and the
  upstream Python with the real patched vLLM.
- **Faked, exactly two probes** (T3 plan §7; `tests/t3_fake_vllm/preflight_seam.py`,
  `FAKED_ON_LINUX`):
  - `nvidia-smi`, with the A100 answer. This includes its foreign-compute-process query
    (`foreign_gpu_pids`), which runs `nvidia-smi` itself.
  - `vllm_cli_flags`, because `vllm serve --help=all` needs libcuda.

  Every other preflight probe is real, including the `/workspace` mount, the vLLM version and the
  CUDA version that torch reports. `FAKED_ON_MAC` is not used.
- **D5 runs on the real installed vLLM** (wrapper branch `real_python`): 24 files, with a difference
  set of exactly `{scheduler.py, request.py}`.
- vLLM is replaced by the fake server only for `-m vllm.entrypoints.openai.api_server`, through the
  `PAPER1_UPSTREAM_PYTHON` wrapper. The server runs on the upstream Python.
- **Fake service time:** qualify 20 ms + 1 ms/token; estimate and collect 200 ms + 10 ms/token.
- **Runtime-config:** none of the keys init writes are changed; there is no overlay.
- **Hooks:** the only hook is the reduced pilot collect's `test_allow_target_overrides` with `run_ids`
  and target overrides (T3 plan §6 Q2(a)), set in-process by the T3 launcher, never in a file.

## 3. Rules

1. **Nothing is installed into `/opt/paper1-harness-venv`.** pytest goes into `/workspace/t3-venv`:
   - created with `uv venv --python /opt/paper1-harness-venv/bin/python /workspace/t3-venv`. The final
     image has `uv` 0.6.6 at `/usr/local/bin/uv`, checked in image 2d `ce3c0bb43e47`; recheck in 2e.
   - one `.pth` file pointing at the harness venv's site-packages, so `paper1` is the image's own;
   - `uv pip install --python /workspace/t3-venv/bin/python pytest==9.1.1` (the `uv.lock` version).
     This is the only download besides the weights.
   - Fallback if 2e has no `uv`: `/opt/paper1-harness-venv/bin/python -m venv /workspace/t3-venv` (the
     harness venv has no pip, but `ensurepip` is present, so the new venv gets pip), then
     `/workspace/t3-venv/bin/pip install pytest==9.1.1`, then the same `.pth` file.
2. **`tests/` comes from the exact build commit:**
   - on the Mac, `git archive <build commit> tests docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh | gzip > t3-tests.tgz`,
     with its SHA-256 recorded. The sign helpers are the guide's own; the image does not carry `docs/`.
   - copy with `ssh … 'cat > /workspace/t3-tests.tgz' < t3-tests.tgz`;
   - on the pod, `sha256sum` must match before it is extracted.
3. **Weights:** `hf download` of the two pinned revisions into `/workspace/hf-weights`. Use
   `HF_HUB_DISABLE_XET=1` if Xet stalls, as in guide B4. Then the real `prepare-assets` into
   `/workspace/assets`.
4. **Evidence collected on the pod**, under `/workspace/t3-evidence/`:
   - `lag_probe.py`: sleep overshoot p99, and dispatch lag p99 at 6 and 12 rps (the measurement of
     T3 plan §10);
   - `cpu.max` and `cpu.stat` before and after the chain;
   - `nproc`, `uname -a`, `cat /proc/cpuinfo | head`;
   - the image digest;
   - pytest output with `--junitxml`;
   - every chain log and the campaign trees (exported tars, not whole weights).
5. **Copy to the Mac before terminate:** `rsync` into
   `~/paper1-results/t3-cpu-pod-<date>/`, then `sha256sum` on both sides. Terminate only after the
   researcher says so.
6. Prompt text never leaves the pod except inside the export tar, which already contains it by design.

## 4. Steps

| Step | Who | Command / check |
|---|---|---|
| P1 | researcher in chat | approve: create the pod (type, price, cap above) |
| P2 | Claude | create the pod with the 2e template (80 GB container disk, 200 GB volume at `/workspace`); read back `RUNNING`, ssh up |
| P2b | Claude | **before anything else**, read `nproc`, `cat /sys/fs/cgroup/cpu.max`, `grep MemTotal /proc/meminfo`, `cat /sys/fs/cgroup/memory.max`, `df -h /workspace`, `findmnt /workspace`; compute effective vCPU (quota/period) and RAM in GiB. If vCPU < 16, RAM < 64 GiB or `/workspace` is not its own mount: stop, report, and ask to delete the pod and take the next size up. Never fake the probe |
| P3 | Claude | copy `t3-tests.tgz` (SHA check), `lag_probe.py`; make `/workspace/t3-venv` |
| P4 | Claude | weights download + `prepare-assets`; record the time |
| P5 | Claude | `lag_probe.py`, `cpu.max`, `cpu.stat` (before) |
| P6 | Claude | In `/workspace/t3` (the extracted tarball), inside `tmux`: `T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 /workspace/t3-venv/bin/pytest --gate tests/test_t3_rental_day_chain.py --junitxml …`. This runs the stage-2 qualify test and the full-chain test; the code under test is the image's own |
| P7 | Claude | `cpu.stat` (after); collect the evidence; rsync to the Mac; SHA check |
| P8 | researcher in chat | approve: terminate the pod |
| P9 | Claude | delete the pod; read back that it is gone; write `docs/evidence/t3-cpu-pod-<date>/README.md` |

**Go for rental 4** only if P6 is `passed` for every T3 test (not skipped), the evidence is on the Mac,
and the measured lag is recorded.

**Red:**
- **The defect is in test code** (`tests/`, the chain, the fake server): fix it on the Mac, commit,
  make a new `t3-tests.tgz` from that commit (SHA recorded), copy it, and rerun on **the same pod**
  within what is left of the 4 h cap. No rebuild. Stages 3–5 have never run, so this is the likely case
  on the first run.
- **The defect is in `src/`** (or anything else baked into the image): stop the pod run, fix, rebuild
  with a new tag, and go through a new approval round from the build step.

## 5. Gate semantics (proposal)

- On the Mac (T8): the qualify-stage test must be `passed`. The full-chain test skips on Darwin with
  the reason "post-qualify stages run on Linux only (decision 2026-11-21)", even under `--gate`. That
  is the only allowed skip.
- On the CPU pod (T9): under `--gate`, every T3 test must be `passed`; a skip fails the gate.

## 6. After the 2e push (2026-11-22)

- Image: `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` — **pass 2e SUPERSEDED 2026-11-22**: use pass 2f `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (template `iqohd78gsq` renamed `paper1-harness-2f`, release `93aa54ac…b3a1`, `docs/evidence/pass2f-build-2026-11/`) — **pass 2f SUPERSEDED 2026-11-23**: use pass 2g `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (template `iqohd78gsq` renamed `paper1-harness-2g`, release `8ab788a6…fdb8`, `docs/evidence/pass2g-build-2026-11/`) — **pass 2g SUPERSEDED 2026-11-23**: use pass 2h `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` (template `iqohd78gsq` renamed `paper1-harness-2h`, release `f054e2a9…be2c`, `docs/evidence/pass2h-build-2026-11/`)
  (template `iqohd78gsq`, `paper1-harness-2e`; `docs/evidence/pass2e-build-2026-11/PUSH.md`). It has
  `uv` 0.6.6, so P3 needs no fallback.
- **T9 rerun (2026-11-22): image 2f** `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60`
  (template `iqohd78gsq` renamed `paper1-harness-2f`; `docs/evidence/pass2f-build-2026-11/PUSH.md`), release `93aa54ac…b3a1`.
  B6 copies `docs/evidence/pass2f-build-2026-11/release-build-receipt.json`. The rerun evidence also
  records `ulimit -Sn`/`-Hn` (guide C3) and `open_files_soft`/`open_files_hard` from the server start events.
- **The T9 evidence must show two items explicitly** (moved from the pre-push checklist):
  1. The preflight report of the chain: `preflight_ok` true, with only `FAKED_ON_LINUX` faked
     (`nvidia-smi` with its foreign-process query, and `vllm --help=all`). Every other probe is real,
     including `/workspace` free disk, vCPU, RAM and the vLLM version.
  2. `init-campaign` v4 in the image with D5 on the real patched vLLM: the wrapper log shows the
     `real_python` branch, and `source-manifests.json` has a difference set of exactly
     `{vllm/v1/core/sched/scheduler.py, vllm/v1/request.py}`.
- No A100 rental until T9 is green.
- The next image build uses `scripts/build_with_prepull.sh`. It pulls both base digests first, with a
  time limit per attempt and retries, then runs `build-release.sh` unchanged (that script is
  release-tracked, so it is not edited).

## 7. Disk layout on a CPU pod (found 2026-11-22 while preparing the create command)

RunPod's create-pod schema says that a host-local **persistent mount is "Disallowed on CPU pods"**, and
that CPU pods ignore a template's mount. The A100 layout (80 GB container disk plus a 200 GB local
volume at `/workspace`) therefore cannot be built on a CPU pod.

The closest layout is **an 80 GB container disk plus a 200 GB network volume (STANDARD) mounted at
`/workspace`**, in the pod's data center:
- The real preflight disk probe accepts it: `/workspace` must be its own mount, not the root, and not
  `rootfs`, `tmpfs`, `ramfs` or `devtmpfs` (`nvidia_qualification.py:417-470`). It needs at least
  100 GB free, and about 160 GB stays free after the weights and assets. Nothing is faked.
- The difference from the A100 is recorded in the T9 evidence: the filesystem type of `/workspace`
  (network, not local) and slower I/O, for example for `prepare-assets`.
- Data center: one with both cpu3g at 32 vCPU (availability HIGH) and network volumes, read
  2026-11-22: EU-RO-1 (proposed), EU-NL-1, EU-CZ-1, EUR-IS-1, US-NE-1.
- The volume is a second billable resource. It bills until it is deleted, so it is deleted together
  with the pod at P9, on the researcher's command.

## 8. T9 rerun on image 2f (prepared 2026-11-22; runs only after the researcher's "go")

**Stock and state** (reads of 2026-11-22):
- `cpu3g` at 32 vCPU: availability HIGH in EU-RO-1, among others; 0.04 USD per vCPU-hour, so
  1.28 USD/h.
- `list-pods` and `list-network-volumes` are both empty.

**Commands**, through the Runpod MCP, in this order:
1. `create-network-volume`
   `{"name": "paper1-t9-rerun-workspace", "size": 200, "dataCenter": "EU-RO-1", "type": "STANDARD"}`.
2. `create-pod`
   `{"name": "paper1-t9-rerun-cpu", "templateId": "iqohd78gsq", "cloud": "SECURE", "cpu": {"id": "cpu3g", "vcpuCount": 32}, "disk": 80, "dataCenterIds": ["EU-RO-1"], "mounts": {"network": [{"volumeId": "<id from 1>", "path": "/workspace"}]}}`.
   The template is `paper1-harness-2f`, image `dbf7e1fb…4d60`.

**Cap: 4 h** from pod RUNNING, about 5.1 USD of compute plus a few cents of volume. At the cap, or as
soon as the run ends, delete the pod and then the volume, and read back that both lists are empty.

**Steps:** as in sections 5–7 (P2b, P3, P4 weights, P4 prepare-assets, P5 lag, P6 T3 with `--gate`),
with these changes:
- B6 copies `docs/evidence/pass2f-build-2026-11/release-build-receipt.json`.
- Run the guide's C3 line `echo "nofile soft $(ulimit -Sn) hard $(ulimit -Hn)"` before anything else
  in P2b. **Stop if hard is below 2304.**
- No `ulimit` workaround in the run script. The harness raises the soft limit itself; that is what
  this rerun tests.
- T3 runs both tests (qualify, and the full chain to freeze, rehearsal and the reduced pilot), under
  `--gate`, so the early prerequisite check applies.

**Evidence,** in `docs/evidence/t9-rerun-2026-11-22/` (a new bundle):
- C3 soft and hard;
- `open_files_soft` and `open_files_hard` from `logs/vllm/startup-events.jsonl`;
- preflight with only `nvidia-smi` and `vllm_cli_flags` faked;
- D5 on the real vLLM (difference set `{scheduler.py, request.py}`, the `real_python` branch);
- lag, cgroup, the runs, cost and timeline.

## 9. Next T9 (after the fixes of 2026-11-23)

Changes from section 8, from the review of the T9 rerun:
- **Preflight timing (F1).** Start T3 from `tmux`. Open no new SSH connection to the pod during
  the first five minutes of each T3 test: the qualify test's preflight runs at its start.
- **Mid-estimate fault.** The chain now runs it first: an estimate with `/metrics` answering 500
  must fail with a printed reason, leave no server and free the port. Then the real estimate runs.
- **The 35 s first-token delay** now excludes warm-up requests (`-warmup-`). The chain asserts that
  it hit a measured request.
- **Rehearsal verify-copy (C1).** The copy is placed under `~/paper1-results/rehearsal/` on the
  pod, as in the guide.
- **Report and diagnostics (C2) run on the Mac**, as in the guide (C8R6–C8R7):
  1. Copy the rehearsal export (`/workspace/rehearsal/exports/rehearsal-001/`) to
     `~/paper1-results/rehearsal/<date>/` on the Mac.
  2. Run `verify-copy` there.
  3. Run, with the repo `.venv`: `measurement_report_v4` without `--rehearsal` (must exit 2),
     `measurement_report_v4 --rehearsal` (0), and `diagnostics_v4 --rehearsal` (0).
  4. The outputs go into the T9 evidence.
- **The coverage list** in the T9 README states each item as passed, failed or not covered:
  - preflight and D5;
  - qualify;
  - estimate 7B and 3B;
  - the mid-estimate fault;
  - freeze;
  - rehearsal init, collect, export and verify-copy;
  - report and diagnostics on the Mac;
  - the reduced pilot, including the 35 s measured request;
  - SIGTERM and resume;
  - the `/metrics` fault mid-collect, with no orphan, and `stop-owned` rc;
  - C3 soft and hard; `open_files_*`.
- **Blocking before the next T9:**
  - the budget-scope note (B1–B4) signed and implemented, or the rehearsal will still be refused;
  - the warm-up convergence note (W1) decided and implemented, or the reduced pilot will still fail
    warm-up.

## 10. T9 rerun on image 2g (prepared 2026-11-23; runs only after the researcher's "go")

Both blockers of section 9 are closed: the budget-scope note is signed and implemented (`c6d79ef`),
and the warm-up note W-e is signed and implemented (`f0f4b42`). T8 passed on `f0f4b42`
(`docs/evidence/t8-gate-2026-11-23/`). Image 2g was built from `d94f7d7` and pushed
(`docs/evidence/pass2g-build-2026-11/`, `PUSH.md`).

**Stock and state** (reads of 2026-11-23):
- `cpu3g` at 32 vCPU: availability HIGH in EU-RO-1 (also EU-CZ-1, EUR-IS-1, US-CA-2, US-NC-2);
  0.04 USD per vCPU-hour, so 1.28 USD/h.
- `list-pods` and `list-network-volumes` are both empty. (`list-pods` once read empty while a pod
  ran, so the create result and `get-pod` are the record.)
- Template `iqohd78gsq` read back after the PATCH: `paper1-harness-2g`, image
  `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85`,
  everything else unchanged.

**Commands**, through the Runpod MCP, in this order. They are the same as section 8 apart from the
names:
1. `create-network-volume`
   `{"name": "paper1-t9-2g-workspace", "size": 200, "dataCenter": "EU-RO-1", "type": "STANDARD"}`.
2. `create-pod`
   `{"name": "paper1-t9-2g-cpu", "templateId": "iqohd78gsq", "cloud": "SECURE", "cpu": {"id": "cpu3g", "vcpuCount": 32}, "disk": 80, "dataCenterIds": ["EU-RO-1"], "mounts": {"network": [{"volumeId": "<id from 1>", "path": "/workspace"}]}}`.
   The template is `paper1-harness-2g`, image `478acd92…2a85`.

**Cap: 4 h** from pod RUNNING, about 5.1 USD of compute plus a few cents of volume. The 2f rerun took
1 h 48 min to its stop. This run goes further (rehearsal, reduced pilot, SIGTERM and resume), so expect
more. At the cap, or as soon as the run ends:
1. pack the evidence and match its SHA-256 on the pod and on the Mac;
2. delete the pod, then the volume;
3. read back that both lists are empty.

**Steps:** as in sections 5–9 (P2b, P3, P4 weights, P4 prepare-assets, P5 lag, P6 T3 with `--gate`
from `tmux`), with these changes:
- B6 copies `docs/evidence/pass2g-build-2026-11/release-build-receipt.json`. `/workspace/t3` gets
  `tests/` and the sign helper from the current branch head. No `src` file is copied; the code
  under test is the image's `/opt/paper1` (release `8ab788a6…`).
- C3 first: `echo "nofile soft $(ulimit -Sn) hard $(ulimit -Hn)"`. **Stop if hard is below 2304.**
  No `ulimit` in the run script.
- F1: no new SSH connection during the first five minutes of each T3 test.

**Evidence,** in `docs/evidence/t9-2g-2026-11-23/` (a new bundle; the date is the run's date). The
README lists **each item as passed, failed or not covered**, with its file:
- C3 soft and hard; `open_files_soft` / `open_files_hard` of every server start;
- preflight with only `nvidia-smi` and `vllm_cli_flags` faked; D5 on the real vLLM;
- qualify; estimate 7B and 3B;
- **the mid-estimate fault:** `/metrics` 500 fails with a printed reason, no server is left, and the
  port is free; then the real estimate;
- freeze;
- **rehearsal:** init with a fresh budget (`manifest/pilot-provenance/` present,
  `by_authorization` counting from 0), collect, export, verify-copy under
  `~/paper1-results/rehearsal/` on the pod;
- **report and diagnostics on the Mac:** `measurement_report_v4` without `--rehearsal` (exit 2),
  with `--rehearsal` (0), `diagnostics_v4 --rehearsal` (0);
- **the reduced pilot,** including the 35 s first-token delay landing on a *measured* request (not
  warm-up);
- **W-e gate outcome per run,** from each run's `warmup-evidence.json` (or its failure artifact):
  - `warmup_rule`;
  - `engine_warmth_gate`, `engine_warmth_ratio` (limit 1.5);
  - the number of warm-up requests (= `warmup_min`);
  - the drift values, labelled `DIAGNOSTIC_ONLY`.
  A `WARMUP_ENGINE_NOT_WARM` or `WARMUP_ENGINE_WARMTH_UNMEASURABLE` is reported with its numbers and
  is not rerun;
- **SIGTERM and resume;**
- **the `/metrics` fault mid-collect:**
  - no orphan vLLM process, and the port is free;
  - `stop-owned` gives rc 0 only when nothing remains. If anything remains, rc ≠ 0 with
    `STOP_OWNED_INCOMPLETE`, and that is a failure of this item;
- budget: `budget-usage.json` of each stage shows `budget_scope` and `authorization_elapsed_seconds`;
  no stage is refused on time spent under another authorization;
- lag, cgroup, the runs, cost and timeline.

**Verdict rule:** T9 is green only if every item above is passed. A "not covered" or a failed item
keeps T9 red. **No A100 rental until T9 is green.**

## 11. Next T9 (after T9 on image 2g; decisions of 2026-11-23)

T9 on 2g (`docs/evidence/t9-2g-2026-11-23/`) went through the rehearsal. It found:
- D-1: a SIGTERM left the collect's server running;
- W-1: a warm engine was refused with 99/100 per-token times;
- G-1: the Mac report read the wrong inventory.

Decisions:
- **D-1 (Category A, implemented):**
  - `qualify`, `estimate` and `collect` turn SIGTERM and SIGHUP into a controlled stop: servers
    stopped, the run in progress PARTIAL / `SIGNAL_TERMINATED`, exit 128 + signal;
  - the run's watchdog worker is stopped before recording;
  - the ledger and `budget-usage.json` are written from one snapshot, so a resume is no longer refused
    on the budget;
  - a SIGKILL leaves the server, and `stop-owned` removes it; nothing kills a server on a later start.
- **G-1 (implemented):** the export carries the campaign's workload manifest and two measurement
  inventories after checking the chain freeze pin → manifest → inventories. The report and diagnostics
  refuse another inventory (`ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`, rc 2). Guide C8R7 is rewritten.
- **W-1 (Category B): amendment drafted, NOT signed**
  (`docs/decisions/2026-11-23-paper1-v4-warmup-w1-measurability-amendment.md`, simulation
  `docs/evidence/warmup-sim-w1-2026-11-23/`). Not implemented.

**Blocking before the next T9:**
1. The W-1 amendment signed and implemented. Without it the reduced pilot's 3B run can be refused
   again.
2. T8 under `--gate` on the commit to build, with assets prepared for the new release digest first.
3. A new image, pushed with its own approval, and template `iqohd78gsq` repointed.

**The next T9 must cover, as a real gate (not a by-hand diagnostic):**
- the whole reduced pilot, the 3B run included;
- SIGTERM: collect exits 143, no server and a free port, then a direct resume (no `stop-owned`);
- SIGKILL: an orphan, then `stop-owned` (registry), then a resume in which the next run completes. The
  chain test now does this with two more pilot runs (`chain.SIGKILL_RUN_SUFFIXES`);
- the `/metrics` fault mid-collect;
- the W-e outcome per run;
- the Mac report and diagnostics from the archive's own `workload/` (guide C8R7 as rewritten);
- everything of section 10's list.

**Also on the pod, after T3** (these Linux-only checks are skipped on the Mac):

```bash
cd /workspace/t3 && PYTHONPATH=/workspace/t3 /workspace/t3-venv/bin/pytest -q -p no:cacheprovider --basetemp=/workspace/t3-tmp-unit tests/test_signal_controlled_stop.py tests/test_lifecycle_server_stop.py -k "signal_mid_command or sigkill or holding_the_port or handler_raises"
```

Expected: no skip. On Linux the `PORT_IN_USE` branch of the SIGKILL test and the `/proc` port-owner
test run.

### 11.1 Stale-pin sweep (2026-11-23)

The rental documents were swept for release, image and asset digests still used as live checks (`d69024cd`,
`93aa54ac`, `dd44037e`, `a05eadc3`, `3e2fc001`, `52741e4b`, `release-assets-v2`). Line numbers are those
of today.

Changed:
- Operator guide, C8R7 (lines 397–425, rewritten in c3c38be):
  - the release check reads `C0_RELEASE` (line 416; was `d69024cd…`, then `8ab788a6…`);
  - the report and diagnostics use `--asset-root "$R/extract/workload"`;
  - line 421 runs `release-assets-v2` only as the refusal check (must exit 2);
  - the `ASSETS-OK` check of the repo's `release-assets-v2` was removed (G-1).
- Operator guide, C12, line 534: the release check is C0's (d942475; was `d69024cd…`).
- Operator guide, C0 text, line 190: `8ab788a6…` with 2f, 2e and 2d marked SUPERSEDED (f7e14f7).
- Stage-C sheet, line 229 (the `shasum` check of `a05eadc3…`, pass 2c): marked "pin SUPERSEDED
  2026-11-23, use the release of the operator guide's C0" (c3c38be).
- The 2f image digest `dbf7e1fb…`, marked "pass 2f SUPERSEDED 2026-11-23" with the 2g reference
  (f7e14f7), in 7 places:
  - rental request, 1 line;
  - stage-B sheet, 1 line;
  - stage-C sheet, 1 line;
  - server requirements, 1 line;
  - operator guide, 2 lines;
  - this sheet, 1 line.

Left as they are, history or still valid:
- Stage-B sheet line 138 and rental request line 175 (`a05eadc3…`): they describe stage B and the pass-2c
  build, which are done.
- Rental request line 43 (`52741e4b…`): the shipped workload manifest. It is still the digest in
  `release.json` (lines 51, 474).
- This sheet, §6 lines 123–127 (`93aa54ac…`, 2f): the record of the T9 run on 2f.

## 12. T9 on image 2h (prepared 2026-11-23; runs only after the researcher's "go")

The three blockers of section 11 are closed:
- W-1 signed (`738e78f`) and implemented (`6ad1408`);
- T8 under `--gate` passed on `6ad1408` (`docs/evidence/t8-gate-2026-11-23b/`);
- image 2h built from `5878ec7` and pushed (`docs/evidence/pass2h-build-2026-11/`, `PUSH.md`),
  template `iqohd78gsq` = `paper1-harness-2h`, image
  `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67`.

**Commands**, through the Runpod MCP, as in section 10 apart from the names. Stock is read again at
the "go" (`cpu3g`, 32 vCPU, EU-RO-1 first), and `list-pods` / `list-network-volumes` read empty first:
1. `create-network-volume`
   `{"name": "paper1-t9-2h-workspace", "size": 200, "dataCenter": "EU-RO-1", "type": "STANDARD"}`.
2. `create-pod`
   `{"name": "paper1-t9-2h-cpu", "templateId": "iqohd78gsq", "cloud": "SECURE", "cpu": {"id": "cpu3g", "vcpuCount": 32}, "disk": 80, "dataCenterIds": ["EU-RO-1"], "mounts": {"network": [{"volumeId": "<id from 1>", "path": "/workspace"}]}}`.
   If the container does not start within 15 min (as the first 2g pod), report and wait for the
   researcher's word before deleting it and trying again.

**Cap: 4 h** from pod RUNNING, about 5.1 USD of compute plus a few cents of volume. T9 on 2g took
about 85 min of T3; this run goes further (the 3B run, the SIGKILL stage with two more runs, the
`/metrics` fault). At the cap, or as soon as the run and the post-checks end: pack the evidence,
match its SHA-256 on the pod and on the Mac, delete the pod and then the volume, read back that both
lists are empty.

**Steps:** as in section 10 (P2b, P3, P4 weights, P4 prepare-assets, P5 lag, P6 T3 with `--gate`
from `tmux`), with these changes:
- B6 copies `docs/evidence/pass2h-build-2026-11/release-build-receipt.json`. `/workspace/t3` gets
  `tests/` and the sign helper from the branch head at the "go" (recorded in `tests-commit.txt`). No
  `src` file is copied; the code under test is the image's `/opt/paper1` (release `f054e2a9…`).
- C3 first: `echo "nofile soft $(ulimit -Sn) hard $(ulimit -Hn)"`. **Stop if hard is below 2304.**
  No `ulimit` in the run script.
- **No new SSH connection during preflight** (F1). Each T3 test runs a preflight at its start: the
  qualify test at T+0, the chain at about T+15 min. The run script waits 30 s after launch, then no
  SSH connection is opened until `chain-logs/preflight.log` exists and the chain has moved on (first
  look at T+25 min). Progress before then is read through `get-pod` only.
- After T3, on the pod: the §11 unit tests (`-k "signal_mid_command or sigkill or holding_the_port or
  handler_raises"`, expected no skip), then the post-checks below.

**What the chain test asserts** (a failure turns `rc` non-zero; these are the gate):
- preflight, qualify, the mid-estimate fault (no server, port free), estimate 7B and 3B, freeze;
- rehearsal: init, collect, stop-owned, verify, export, pilot tree unchanged, verify-copy;
- reduced pilot: run 1 COMPLETE; **SIGTERM** → rc 143, `SIGNAL_TERMINATED (SIGTERM)` printed, no
  `server-*.pid`, port free; direct resume (no `stop-owned`); run 2 PARTIAL / `SIGNAL_TERMINATED`;
  **the 3B run COMPLETE**; boot ids equal; the 35 s delay on a measured request; no `TIMED_OUT`;
- **SIGKILL** of a later run → orphan present and port bound → `stop-owned` rc 0, `found_by:
  registry`, port free → resume: the killed run PARTIAL / `previously_started_unclean_exit`, the other
  run COMPLETE;
- **`/metrics` fault** on a further run: a printed reason when rc ≠ 0.

**Post-checks** (scripted, on the pod, after T3; each prints PASS or FAIL; a FAIL keeps T9 red).
Script `tests/t3_fake_vllm/t9_post_checks.py` (reads only; its helpers were tried on a Mac fixture
campaign on 2026-11-23, export check PASS; the full script runs first on the pod):

```bash
cd /workspace/t3 && PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.t9_post_checks --basetemp /workspace/t3-tmp --rehearsal-root /workspace/rehearsal --out /workspace/t3-evidence/post-checks.json
```

(O5, fixed 2026-11-24 in test code only: the script now calls the `paper1ctl` next to the running
interpreter, `/opt/paper1-harness-venv/bin/paper1ctl`, and falls back to PATH. On 2h the first run
crashed on a bare `paper1ctl` and needed `PATH=/opt/paper1-harness-venv/bin:$PATH`; tests in
`tests/test_t9_post_checks_paper1ctl.py`.)

It checks:
- no `server-*.pid`, no vLLM process, port 8000 free, and `stop-owned` rc 0 after the `/metrics`
  fault;
- **W-e / W-1 per run**, from every `warmup-evidence.json` (pilot and rehearsal) and every warm-up
  failure artifact: `warmup_rule` names W-1, `engine_warmth_gate`, `engine_warmth_ratio`, and
  `engine_warmth_window_counts` (per window: requests, per-token times; missing share). A run without
  the counts is a FAIL. A missing share above 0.10 is listed (W-1 §2a; diagnostic, not a FAIL);
- **the rehearsal export** holds `workload/manifest.json` and the two measurement inventories, each
  with the SHA-256 of `manifest/export-inventory.json`, and the manifest's SHA-256 equals the freeze's
  `raw_file_inventory` pin;
- the ledger of the reduced pilot: every run's status and reason, listed.

**On the Mac** (guide C8R6–C8R7 as rewritten): copy the rehearsal export to
`~/paper1-results/rehearsal/<date>/`, `verify-copy`, extract, then with the repo `.venv`:
`measurement_report_v4 --asset-root <extract>/workload` without `--rehearsal` (exit 2) and with it
(0), `diagnostics_v4 --rehearsal --asset-root <extract>/workload` (0), and once with the repository's
`release-assets-v2` (must refuse, `ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`, rc 2). The report's
`warmup_per_token` section lists every run's window counts.

**Evidence** in `docs/evidence/t9-2h-2026-11-23/` (a new bundle; the date is the run's date), with
the coverage list of section 10 plus: SIGTERM, SIGKILL, the 3B run, W-1 counts per run, export
members, the Mac refusal of the wrong inventory, the pod unit tests.

**Verdict rule:** T9 is green only if the chain test passes under `--gate`, the pod unit tests pass
with no skip, and every post-check and Mac step passes. **No A100 rental until T9 is green.**

## 13. T9 on image 2i (prepared 2026-11-27; runs only after the researcher's "go")

This section follows the reviewer's review of image 2i (2026-11-27), items P4 and T1–T5. It is the
first run of the v4 estimate path through the real chain: closed-loop μ̂(16) with two replicates,
the check probe, the three failure states and the cap on the wire. Steps not named here are as in
section 12.

**Preconditions (each is a separate approval or commit):**
- P1 is done: `63f08c8`, `412c1d8` and `3718cc0` are on PR #18.
- P2 is done (`3718cc0`): the chain's estimate command timeout is 10 800 s. This is test code; the
  release stays `83dd821e`.
- P3 needs the researcher's approval. It covers:
  - the push of image 2i, then a registry read-back of manifest `sha256:2aa33e4d…be7d`;
  - `PUSH.md`;
  - the Runpod template `paper1-harness-2i`, by digest, with the read-only registry credential;
  - the current-values table of the operator guide.
  Done 2026-11-27 (`7899fce`, `docs/evidence/pass2i-build-2026-11/PUSH.md`): registry digest equals the build;
  template `ek99e8rcua` = `paper1-harness-2i`.

**Commands at the "go"** (Runpod MCP; stock read again first; `list-pods` / `list-network-volumes` read empty first):
1. `create-network-volume` `{"name": "paper1-t9-2i-workspace", "size": 200, "dataCenter": "EU-RO-1", "type": "STANDARD"}`.
2. `create-pod` `{"name": "paper1-t9-2i-cpu", "templateId": "ek99e8rcua", "cloud": "SECURE", "cpu": {"id": "cpu3g", "vcpuCount": 32}, "disk": 80, "dataCenterIds": ["EU-RO-1"], "mounts": {"network": [{"volumeId": "<id from 1>", "path": "/workspace"}]}}`.
   B6 copies `docs/evidence/pass2i-build-2026-11/release-build-receipt.json`.

**Pod.** As for 2h: `cpu3g`, 32 vCPU / 128 GB, Secure, EU-RO-1 first. The 2h price was
**1.28 USD/h**; the price is read again from stock at the "go". Network volume: 200 GB STANDARD at
`/workspace`. The preflight requires at least 16 vCPU, 64 GB RAM and 100 GB free on `/workspace`
as its own mount.

**What runs (P6), from `tmux`, under `--gate`:**

```bash
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml=/workspace/t3-evidence/junit.xml --basetemp=/workspace/t3-tmp tests/test_t3_rental_day_chain.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py
```

- The second file is new to T9. It holds the two Linux-only scenarios (T1) and the UNRESOLVED
  scenario.
- `/workspace/t3` gets `tests/` from the branch head at the "go" (recorded in `tests-commit.txt`).
  Because `test_nvidia_preflight_pass2d.py` imports `analysis.preregistered` at module level, the
  archive also carries `analysis/` (found in the 2i in-image run). No `src` file is copied.
- The run script and the F1 rule (no SSH during a preflight) are as in section 12.
- There are now **four preflights**: the qualify test, the chain, and the two scenario fixtures.
  The first look is after `chain-logs/preflight.log` of the chain exists. During the scenarios, read
  progress through `get-pod` only.

**Expected duration (inferred; the only run of the new estimate path so far is the Mac
UNRESOLVED scenario):**

| Stage | Expected | Basis |
|---|---|---|
| Pod start, P2b–P5 (C3, copy, weights, `prepare-assets`, lag) | 15 min | 2h: about 7 min plus margin |
| Qualify test | 15 min | 2h: 862 s |
| Full chain | 140 min | 2h: 80 min with the old estimate. The reviewer puts the new estimate at about 75–80 min; the old estimate's share is not recorded. The old chain plus 60 min |
| Scenario file: shared qualify fixture, UNRESOLVED, DISAGREE, PROBE_TIMEOUT | 80 min | Mac: UNRESOLVED 1 080 s including the fixture. DISAGREE stops after the replicates of one model; PROBE_TIMEOUT after the replicates and part of the probe. Each is taken as up to 25 min |
| Unit tests, post-checks, T2/T3 extraction, packing | 15 min | 2h: about 5 min plus the new extraction |
| **Total** | **about 265 min (4.4 h)** | |

**Caps (researcher's decision, 2026-11-27: loosened from the reviewer's 1.5 × rule):**
- The expected total (4.4 h) has never been measured: the new estimate path has not run through the
  chain yet. A cap that cuts a run that would have passed costs a second rental, which is more than
  the margin. So the cap is a guard against a hung run, not a money limit.
- **Checkpoint at 6.6 h** from pod RUNNING (1.5 × expected): read progress. If the logs still advance
  (a new stage started, or tests passing in the last 30 min), let it run on. If no log has advanced
  for 30 min, stop early: pack the evidence and report.
- **Hard cap 10 h** from pod RUNNING, about **13 USD** of compute at 1.28 USD/h, plus a few cents of
  volume (about 2.3 × expected).
- Expected cost is about 5.7 USD.
- The stage limits inside the chain are unchanged (`STAGE_LIMITS`): qualify 7 200 s / 5 USD,
  estimate 14 400 s / 10 USD. The estimate command's subprocess timeout is now 10 800 s.

**Stop rule:**
- At the hard cap, stop, even mid-stage. A stage running at the cap is never restarted. That T9 is
  INCONCLUSIVE, not red.
- Before deleting anything:
  1. pack the evidence (the logs, junit, `capacity-*.json` and wire-check files of every campaign
     under `/workspace/t3-tmp` and `/workspace/rehearsal`; no weights);
  2. match its SHA-256 on the pod and on the Mac;
  3. delete the pod, then the volume;
  4. read back that `list-pods` and `list-network-volumes` are empty.
- A pod that does not start within 15 min: report and wait, as in section 12.
- A test failure is not retried on the pod. It is reported with its evidence, and the pod is cleaned
  up the same way.

**T9 must show** (from the review; each item is read from evidence, by hand as well as by script):
- **T1.** The three Linux-only T3 tests passed, not skipped. Check the junit for these three:
  - `test_full_rental_day_chain_on_linux`;
  - `test_estimate_replicates_disagree_when_replicate_2_is_slower`;
  - `test_estimate_stops_on_a_check_probe_timeout`.
- **T2.** The cap on the wire, from `chain-logs/cap-on-the-wire.json` (the chain asserts it), read
  by hand in a sample of `generation-params.json`:
  - every MIX1 NATURAL_EOS request (and the `-CAP-QUAL-` replicates): `max_tokens` 1024,
    `ignore_eos` false, no `min_tokens`;
  - every E1 request: `max_tokens` = `min_tokens` = its cell's cap (P02 32, P03 128, P04 256,
    P05 1 024), `ignore_eos` true.
- **T3.**
  - The estimate duration against 10 800 s and against the 14 400 s stage limit, from
    `chain-logs/estimate.log` timestamps and the authorization's usage.
  - The two replicates' relative difference in **every** `qualification/capacity-<m>.json` of every
    campaign of the run: the chain's 7B and 3B, and each scenario's. This answers whether the fake
    engine ever disagrees by chance, and how often.
  - Extraction, read-only on the pod:

```bash
find /workspace/t3-tmp -path '*/qualification/capacity-*.json' -print0 | xargs -0 /opt/paper1-harness-venv/bin/python -c 'import json,sys; [print(p, json.load(open(p)).get("lambda_cap_hat_rps"), json.load(open(p)).get("replicate_relative_diff")) for p in sys.argv[1:]]' > /workspace/t3-evidence/replicate-diffs.txt
```

- **T4.** The section-12 unit tests (no skip) and post-checks, and the Mac-side steps C8R6–C8R7, as
  in section 12.
- **T5.** Any manual step not in this sheet or the guide is recorded as a finding. It is never a
  silent workaround.

**Evidence:** `docs/evidence/t9-2i-<run date>/`, a new bundle.

**Verdict rule:**
- T9 is green only if T1–T4 hold and no T5 finding blocks.
- If T9 is green: the evidence folder, then the pilot-2 run table and budget caps for review.
- **No A100 pod before that review.**

## 14. T9 on image 2j (prepared 2026-11-27; runs only after the researcher's "go")

This is section 13 with the changes below. The caps (checkpoint 6.6 h, hard cap 10 h), the stop rule and T1–T5 are unchanged.

**Image and template:**
- Image 2j: manifest `sha256:4def3ac2…a53ad`, release `044b1fd7…2eeb` (`docs/evidence/pass2j-build-2026-11/`).
- The push, the `PUSH.md` and a template `paper1-harness-2j` follow the researcher's push approval.
- Pushed 2026-11-27 (`docs/evidence/pass2j-build-2026-11/PUSH.md`): template `sy54lcl3fo` = `paper1-harness-2j`. Create commands as in section 13, with `"templateId": "sy54lcl3fo"`, volume `paper1-t9-2j-workspace`, pod `paper1-t9-2j-cpu`, B6 receipt from `pass2j-build-2026-11`.

**Test bundle (X6):**

```bash
git archive "<commit>:research/paper1-stochastic-service-queueing" tests analysis configs docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh | gzip -n > t3-tests.tgz
```

- It now carries `configs/`. Without it, `test_forced_error_rate_is_unresolved_through_the_real_runtime` failed on the 2i pod.
- The same bundle was unpacked and collected in image 2j before the rental: 27 tests collected, 22 no-preflight tests passed.

**Estimate commands:**
- The chain passes `--release` to `estimate` (X1).
- The operator guide's C7 does too.

**Never set `T3_LOCAL_FAKE_HARDWARE` on a pod.**
- `run-t3.sh` for 2j starts with `unset T3_LOCAL_FAKE_HARDWARE`, and the evidence records `env | grep T3_` (expected empty).
- The seam refuses the switch when a Runpod marker (`RUNPOD_POD_ID`, `RUNPOD_POD_HOSTNAME`) is in its own environment or in PID 1's (`/proc/1/environ`, since a non-interactive SSH command does not inherit the container's environment). Reviewer A4; test `tests/test_local_fake_hardware_guard.py`.
- It exists only for the local in-image check.
- `run-t3.sh` does not set it.
- On the pod, `shell-ulimit.txt` and the preflight report show the real vCPU, RAM and disk.

**What the local check could not cover, and T9 must:**
- the full chain past the mid-estimate fault;
- the DISAGREE and PROBE_TIMEOUT scenarios;
- the cap on the wire;
- the estimate duration and the replicate differences.

Under emulation on the Mac, one qualify failed the overhead-fidelity gate and one qualify server left a stale pid file. Both steps passed on the 2i pod. If either recurs on the pod, it is a T9 finding, not an emulation effect.

**T6 (reviewer A1–A5 ruling, 2026-11-27): the fake-server stop log of the whole run.**
- `run-t3.sh` ends with `python -m tests.t3_fake_vllm.server_stop_tally /workspace/t3-tmp /workspace/rehearsal`, written to `server-stop-tally.json`.
- It reports: servers launched; servers that got a terminating signal and reached `finally_end`; servers that never reached `finally_end`; stale `server-<pid>.pid` files.
- The chain's own SIGKILL stage kills one collect on purpose, then `stop-owned` stops its server. Servers of that stage are listed, not counted as an anomaly. Any other unfinished server or stale pid is.
- **If a stale pid or a qualify fidelity failure occurs on the pod: no rerun.** Collect the logs (`server-events.jsonl`, `launch-*.json`, the stage logs) and report.

## 15. T9b on image 2j (prepared 2026-11-28; runs only after the researcher's "go")

Reviewer ruling 2026-11-28 (N5). Same image and template (`sy54lcl3fo`, `4def3ac2…`); the same pod type and volume as section 14. **What runs, in this order:**
1. **Client-ceiling benchmark (N2, L1 dry run):** `python -m tests.t3_fake_vllm.client_ceiling --workdir /root/l1 --campaign-dir /workspace/l1-campaign` and the same with `--campaign-dir /root/l1-campaign` (the network volume and the container disk), 32 and 1 024 tokens, closed and open loop. Output kept as `ceiling-network-volume.json`, `ceiling-container-disk.json`.
2. **The three estimate scenarios and the in-process forced-error test**, redesigned (N3: each measures the ceiling on its campaign disk at start and sizes its service time to need at most half of it; `scenario-ceiling.json` in the scenario logs):

```bash
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml=/workspace/t3-evidence/junit.xml --basetemp=/root/t3-tmp tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py
```

   **Added by the ruling of 2026-11-28 (after N7):** step 1 runs on **both** disks and reports, for each, persist() median, p99 and max (`persist` block of the JSON; p99 and max added to `client_ceiling.persist_bench`), plus `findmnt -T` and `df -h` of each directory. Also on both disks, the N7 send-path tool at the measured disk speed (no added delay):
   `PYTHONPATH=/opt/paper1/src:/workspace/t3:/workspace/t3/tests /workspace/t3-venv/bin/python docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py --root <dir>/n7 0`, giving `n7-network-volume.jsonl` and `n7-container-disk.jsonl`. These go in the pre-deletion checklist. About 8 more minutes.

   `--basetemp` is on the **container disk** (`/root`, 80 GB), as a campaign is on an A100 pod's own disk; the N3 sizing would also keep it valid on the network volume, only slower. The full chain is not rerun (it passed in section 14).

**Expected duration (inferred):** pod start and P2b–P5 about 15 min; benchmarks about 6 min; scenario file about 50 min (qualify fixture about 18 min, UNRESOLVED about 10, DISAGREE about 6, PROBE_TIMEOUT about 15); wrap-up about 10 min. **About 80 min.**

**Caps (the researcher's rule of 2026-11-27):** checkpoint at 2 h (1.5 × expected, continue if logs advance); **hard cap 3 h** from pod RUNNING, about 3.9 USD at 1.28 USD/h, plus a few cents of volume. Expected cost about 1.7 USD.

**Pod-side wrap-up** as in section 14 (`after-t3.sh`, 60 min self-stop if not copied, hard cap stop), with the pack list extended by the checklist below.

**Pre-deletion checklist (N5).** Before `delete-pod`, every item is copied to the Mac and its SHA-256 matched there; the README lists each with its SHA:
- `t3-evidence/` (pytest log, junit, rc, start/end, ulimit, env, unit tests, post-check output if any, T6 tally);
- `ceiling-network-volume.json`, `ceiling-container-disk.json`, `n7-network-volume.jsonl`, `n7-container-disk.jsonl`, `findmnt`/`df` of both;
- every scenario log under `t3-tmp/estimate-scenarios0/t3/logs/`, including `scenario-ceiling.json`;
- every `qualification/` JSON and every `capacity-cl/*/rep*/` directory (bundle, observations, run-timings, generation-params, admission traces) of the scenario campaign and of the in-process test;
- the fake-server record dirs (`server-events.jsonl`, `launch-*.json`, `injected-*.jsonl`);
- P2b–P6 records (`pod/`).
Prompt text is never copied: the traces and JSON were checked to carry none (`"prompt_text_stored": false`).

**Verdict rule:** T9b is green when the three scenarios and the in-process test pass with their unchanged assertions, the benchmark JSON files are on the Mac with matched SHA, and T6 shows no unfinished server and no stale pid. **No A100 pod before T9b is reported.**

### 15.1 Correction after T9b (2026-11-28)

**The scenario campaign cannot be on the container disk.**
- T9b ran with `--basetemp=/root/t3-tmp`. The production preflight refused it: `WORKSPACE_DISK_PROBE_FAILED, INSUFFICIENT_FREE_DISK`.
- The campaign directory must be on the persistent `/workspace` mount (`nvidia_qualification.py:486-550`).
- A rerun of the three scenarios uses `--basetemp=/workspace/t3-tmp`. N3 then sizes their service time from the network-volume ceiling (about 10 req/s, so about 3.2 s).

**Expected time and caps for that rerun (inferred).**
- Expected: pod start and P2b–P5 15 min; scenario file 2–2.5 h; wrap-up 10 min. About 2.7 h.
- Checkpoint 4 h (1.5×). Hard cap 6 h.
- At 0.88 USD/h (`cpu3m` 16) that is about 2.4 USD expected and 5.3 USD at the cap.

**Before any rental:** a dry-run of the full scenario command in the 2j container on the Mac, not only step 1. The wrap-up's copy wait stays 60 min. The Mac copies as soon as `PACKED` appears.

Evidence: `docs/evidence/t9b-2j-2026-11-28/`.

## 16. T9 on the next image (D4 + D3 + R2; release ea14a2cf), prepared 2026-11-30, runs only after the researcher's "go"

**Image and release (filled 2026-11-30, after the build):**
- Image 2k, built 2026-11-30 from `022787e`: manifest `sha256:ff1e9ef0ec5bdddd726957a0c7e78f88d0db2cd20f98e097446822c155449528`. Release `ea14a2cf…24ff` (99 files), build code `b5ab83fe…`. Evidence: `docs/evidence/pass2k-build-2026-11/`.
- **Pushed 2026-12-01** (`docs/evidence/pass2k-build-2026-11/PUSH.md`): the registry digest equals the build. Template **`w2dkxotzfs`** = `paper1-harness-2k`.
- Pod and volume as in sections 13–14: `cpu3g`, 32 vCPU, Secure, EU-RO-1 first; a 200 GB STANDARD network volume at `/workspace`. Names `paper1-t9-2k-cpu` and `paper1-t9-2k-workspace`. Stock and price are read again at the "go".

**One script set (`docs/evidence/t9-2k-dryrun-2026-11-30/scripts/`).**
- Every command this T9 sends to the pod is in these files, so the dry-run and the pod run execute the same text:
  - `t9-mac.sh` (Mac driver, one subcommand per step);
  - `run-t9.sh` and `after-t9.sh` (pod, in tmux);
  - `step1-bench.sh`, `t9_d4_extract.py`, and `lag_probe.py` (byte-identical to earlier T9s).
- The scripts travel inside the test bundle. The pod runs them from `/workspace/t3/docs/evidence/t9-2k-dryrun-2026-11-30/scripts/`, and `p6` prints their SHA-256.
- Mac side, with `T9_HOST`, `T9_PORT`, `T9_DIR`, `T9_NAME` set, the steps run in this order:
  1. `bundle`, `p2b`, `p3`, `p4`, `p5`;
  2. `p6`, with `T9_HARD_CAP_UTC` set to pod RUNNING + 10 h;
  3. `status` (only after the chain's preflight, F1);
  4. `copy`: waits for `PACKED`, copies the two archives and the rehearsal export, matches the SHA-256, then touches `COPIED`;
  5. `mac-steps` (C8R6–C8R7);
  6. then delete the pod and the volume, and read back that both are gone.

**What `run-t9.sh` runs, in order:**
1. Step 1: `client_ceiling` and the N7 tool on the network volume and on the container disk.
2. The D4/D3 tests on Linux: the R3 sweep first, then every `test_d4_*` file and `test_d3_capacity_reason_order.py`.
3. The T3 chain and the three scenarios under `--gate`, with `--basetemp=/workspace/t3-tmp` (§15.1).

**What `after-t9.sh` runs:**
- the §12 unit tests;
- `t9_post_checks`;
- the T6 tally;
- the replicate diffs;
- `t9_d4_extract.py`, which writes `d4-extract.json`;
- packing, then a 60-min copy wait before `kill 1`.

**Expected time and caps (inferred).**

| Stage | Expected |
|---|---|
| P2b–P5 | 15 min |
| Step 1 | 10 min |
| D4/D3 tests | 15 min |
| Chain | 140 min (as 2i/2j) |
| Scenarios at their designed rate | 60 min |
| Wrap-up | 15 min |
| **Total** | **about 4.3 h** |

- Checkpoint at 6.5 h (1.5×). Continue if the logs advance.
- **Hard cap 10 h** from pod RUNNING. At 1.28 USD/h that is about 5.5 USD expected and 12.8 USD at the cap, plus a few cents for the volume.
- Stop rule as in section 13: at the cap stop, never restart, and the result is INCONCLUSIVE.

**Reviewer rulings of 2026-11-30 (relayed by the researcher):**
1. **Poller read count: dropped for this T9; no source change.**
   - Report instead, per qualification replicate (`d4-extract.json`, `per_replicate`):
     - `live_stop.read_errors`;
     - that `poller_join_timed_out` is absent;
     - `d16_at_stop` against the target;
     - the attempts used against the attempt budget and the completions;
     - the share of time at c = 16.
   - A read count in `live_stop` is recorded for the DEV image, as evidence only.
2. **The p99 < 1 ms threshold** (`test_d4_send_path.py::test_slow_write_does_not_delay_sends`).
   - The emulated dry-run result is accepted as an emulation baseline: 1.21 / 0.99 / 1.05 ms, 0 late sends, and lag during writes not above lag outside writes.
   - If the threshold fails on the pod: no rerun and no reinterpretation. Report the late sends, the lag during against outside writes, the pod's `lag_probe` baseline and the host load. The reviewer decides.

**Reviewer acceptance of the dry-run (2026-11-30)** as engineering evidence under emulation: image 2k, the in-image checks in both modes, the chain and the three scenarios, the Mac steps, and the fixes D1–D3. It does not replace T9. Push and T9 each wait for the researcher's approval.

**Pod class.** If `cpu3g` at 32 vCPU is refused for capacity, a smaller class is allowed only if P2b shows at least 16 effective vCPU and 64 GB. Otherwise delete the pod at once and report.

**Step 1 changed for M2 (fixed 2026-11-30, before any pod data):**
- `client_ceiling` runs three times per disk, interleaved: network, container, network, container, network, container.
- `ceiling_compare.py` writes `ceiling-compare.json`: per token count (32 and 1 024), each disk's runs, its median and spread, and the network-volume median against the container-disk median.
- The N7 tool runs once per disk.
- Step 1 now takes about 20 min, so the expected total is about 4.5 h. The caps are unchanged: checkpoint 6.5 h, hard cap 10 h.

**T9 must show (reviewer, 2026-11-30):**
- **M1.** N7 on the network volume: 0 late sends and lag p99 under 1 ms at 6.7 req/s. If it fails, the rule above applies: no rerun; the reviewer decides.
- **M2.** Closed-loop ceiling, network volume against container disk, at 32 and at 1 024 tokens: three interleaved runs per disk, medians compared, spread reported. The acceptance is the signed 5 % on the medians.
  - This procedure was fixed after the dry-run's single emulated runs (−7.7 % at 1 024 tokens, +3.7 % at 32) and before any pod data.
  - If the medians still differ by more than 5 %: no rerun. Report where the time goes; the reviewer decides.
- **M3.** The full chain and the three scenarios passed, not skipped; cap on the wire.
- **M4.** For each estimate and each replicate:
  - estimate duration against its limits;
  - replicate differences;
  - per replicate: `read_errors`, no `poller_join_timed_out`, `d16_at_stop` against the target, attempts used against needed, and the share of time at c = 16 (`d4-extract.json`, `per_replicate`).
- **M5.** The R3 sweep and the T-D4 tests in the image, on native Linux.
- **M6.**
  - T6 stop tally, Linux unit tests and post-checks;
  - `persist()` statistics on both disks (`ceiling-compare.json`, `persist`);
  - `record_age_max_ms`;
  - the `lag_probe` baseline.
- **M7.** The Mac-side C8R6–C8R7. Every file of the pre-deletion checklist is copied and its SHA-256 checked before the pod is deleted.
- **M8.** Any manual step outside the sheet is a finding.

**Recorded for the DEV image (evidence only):** write `run-timings.json` on the unwinding path of an interrupted run where possible. In the dry-run, the runs ended by SIGTERM, SIGKILL and the `/metrics` fault had none.

**After T9:** the evidence folder and the report to the reviewer. If T9 is green, the pilot-2 run table and budget caps go for review, with L1 as their first step.

**Before the rental:** a dry-run of this whole section in the image container on the Mac, every command with its exact flags and paths. The renting rule of 2026-11-30 applies.
- Dry-run of 2026-11-30: `docs/evidence/t9-2k-dryrun-2026-11-30/`.
- The changed step 1 was run again in the same container (README there, "Step 1 rerun for M2").

**Must-show at this T9:** the earlier list (T1–T6, cap on the wire, the Mac-side steps with the export copied before deletion), plus:
- **Note §9 acceptance:**
  - the N7 tool on the network volume: 0 late sends and dispatch lag p99 < 1 ms at 6.7 req/s (also at 4.3 and 4.6);
  - the closed-loop ceiling on the network volume within 5 % of the container disk;
  - `record_age_max_ms` per run;
  - the full chain and the three estimate scenarios at their designed rate;
  - cap on the wire, T6, and the Mac steps.
- **The R3 sweep** (`tests/test_d4_r3_sweep.py`), run on Linux: all 8 paths.
- **Per qualification replicate** (reviewer, 2026-11-30):
  - the poller's read count and `live_stop.read_errors`, plus `poller_join_timed_out` if present;
  - the share of time at c = 16, against the 0.62 of the 2j chain.

### 16.1 The basetemp disk of every step (K5, reviewer ruling of 2026-12-02)

T9 on image 2k ran the D4/D3 tests with `--basetemp=/workspace/t3-tmp-d4`, on the network volume. That choice was the script's; the sheet did not name it. Five tests failed there (T9 M5). K1–K4 (`docs/evidence/k1-k5-2026-12-02/`) showed that these five assume a fast `tmp_path`. They now carry `@pytest.mark.basetemp_disk("local")`. A probe in `tests/conftest.py` fails them in setup, with the measured persist time, when `tmp_path` is slower than 20 ms per persist (`tests/basetemp_disk.py`).

| Step | Where (T9 script) | `--basetemp` | Disk | Need |
|---|---|---|---|---|
| p5: cgroup and mount probe tests | `t9-mac.sh p5` | `/workspace/t3-tmp-probe` | network volume | none; it probes `/workspace` on purpose |
| 1: N7 tool and `client_ceiling` | `step1-bench.sh` | `/workspace/t9-disk`, `/root/t9-disk` | both | both by design (M1, M2) |
| 2: D4/D3 tests | `run-t9.sh` | was `/workspace/t3-tmp-d4`; **next run: `/root/t3-tmp-d4`** | **container disk** | five tests need a local disk (marker); the other tests passed on both disks |
| 3: T3 chain and three scenarios, `--gate` | `run-t9.sh` | `/workspace/t3-tmp` | network volume | by design: the campaign is on `/workspace` as the preflight requires; N3 sizes the fake service time from that ceiling (§15.1) |
| after-T9 unit tests | `after-t9.sh` | `/workspace/t3-tmp-unit` | network volume | none (passed on it in T9) |
| post-checks | `after-t9.sh` | `/workspace/t3-tmp` | network volume | reads step 3's output where it is |

Rules from now on:
- Every pytest step in a sheet names its `--basetemp` and the disk under it.
- A test that needs a local disk carries the marker. On a slow disk it fails in setup with the measured value, never with another signature.
- The T9 scripts under `docs/evidence/t9-2k-dryrun-2026-11-30/scripts/` are evidence and stay unchanged. The next script set (the pilot-2 rental-day dry-run, run-table item 8) uses `/root/t3-tmp-d4` for step 2.
