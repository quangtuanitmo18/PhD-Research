# Pass 2e, T3 on a RunPod x86 CPU pod (stages 3–5 and the T9 gate) — sheet for review

Status: DRAFT for review (2026-11-21). Decided on 2026-11-21: on the Mac, T3 stops after qualify,
because macOS `sleep` overshoots by about 10 ms at p99 and the amd64 image under Rosetta by 6.1 ms
(T3 plan §10). Stages 3–5 (estimate → freeze → rehearsal → export → verify-copy → report → reduced
pilot) run on native amd64 Linux, in the pushed pass-2e image, on a CPU pod. Nothing here runs before
the image is built and pushed (T9, separate approvals), and each pod create and delete is a separate
command from the researcher in chat.

## 1. Pod

| Item | Value | Why |
|---|---|---|
| Type | RunPod CPU pod `cpu3g`, 16 vCPU, 64 GB RAM, Secure Cloud | x86 Linux, a real kernel timer; RAM for 2 fake servers plus the harness |
| Price | 0.04 USD per vCPU-hour → **0.64 USD/h** (catalog read 2026-11-21, availability HIGH in EU-RO-1, US-MD-1 and others) | |
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:<2e digest>` (private), template with the registry auth | the image the A100 will run |
| Disk | container disk ≥ 120 GB (image about 30 GB; weights 20 GB; prepared assets 20 GB; campaigns and logs) | checked against the CPU-pod limit at creation |
| Ports | 22/tcp only, `startSsh` | |
| Cap | **4 h / 3 USD**; stop at the cap whatever the state | expected run: about 1.5–2 h for T3 plus about 15 min of setup |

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
   - created with `uv venv --python /opt/paper1-harness-venv/bin/python`;
   - one `.pth` file pointing at the harness venv's site-packages, so `paper1` is the image's own;
   - `uv pip install pytest==<lockfile version>`. This is the only download besides the weights.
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
| P2 | Claude | create the pod with the 2e template; read back `RUNNING`, ssh up |
| P3 | Claude | copy `t3-tests.tgz` (SHA check), `lag_probe.py`; make `/workspace/t3-venv` |
| P4 | Claude | weights download + `prepare-assets`; record the time |
| P5 | Claude | `lag_probe.py`, `cpu.max`, `cpu.stat` (before) |
| P6 | Claude | In `/workspace/t3` (the extracted tarball), inside `tmux`: `T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 /workspace/t3-venv/bin/pytest --gate tests/test_t3_rental_day_chain.py --junitxml …`. This runs the stage-2 qualify test and the full-chain test; the code under test is the image's own |
| P7 | Claude | `cpu.stat` (after); collect the evidence; rsync to the Mac; SHA check |
| P8 | researcher in chat | approve: terminate the pod |
| P9 | Claude | delete the pod; read back that it is gone; write `docs/evidence/t3-cpu-pod-<date>/README.md` |

**Go for rental 4** only if P6 is `passed` for every T3 test (not skipped), the evidence is on the Mac,
and the measured lag is recorded.

**Red:** fix, rebuild with a new tag, and a new approval round from the build step.

## 5. Gate semantics (proposal)

- On the Mac (T8): the qualify-stage test must be `passed`. The full-chain test skips on Darwin with
  the reason "post-qualify stages run on Linux only (decision 2026-11-21)", even under `--gate`. That
  is the only allowed skip.
- On the CPU pod (T9): under `--gate`, every T3 test must be `passed`; a skip fails the gate.
