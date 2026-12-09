# Paper 1 NVIDIA Rental Operator Handoff (`nvidia-campaign-v1`)

> **Authoritative design (2026-11-01, `docs/decisions/2026-11-01-paper1-methodology-revisions.md`):** the only executable scientific plan is the `v2` study contract `configs/nvidia-campaign-v2-main.toml` (`FULL_STUDY`, `b5f35cd14a9cc8f69865b2a5c14ce216015a3cdf522d3948670dcc410af490af`; `186` runs, `492,000` target completions) and its derived phase manifests (`PILOT_ONLY` `30`, `DEVELOPMENT` `135`, `FINAL` `51` runs). The `nvidia-campaign-v1` identifiers below are retained for historical audit and release-integrity checks only. CAP-CAL/DEADLINE-CAL now calibrate on MIX1 / `NATURAL_EOS` / non-`FINAL` prompts with a closed-loop C16 `r0`, and `RQ4b` is deferred (no `external3b` `DEVELOPMENT` split).

- **Campaign ID:** `nvidia-campaign-v1`
- **Contract File:** `configs/nvidia-campaign-v1.toml` (`8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21`)
  - **Amended `v1.1.0` Three-Phase Campaign Architecture (`2026-10-30`):** Shared study contract `configs/nvidia-campaign-v2-main.toml` (`contract_mode = "FULL_STUDY"`, `30` cells: `15` `DEVELOPMENT` + `15` `FINAL`, `186` runs: `54` `TRAIN` + `81` `SELECTION` + `51` `FINAL`, `492,000` target completions / `541,200` measurement attempts; `3` `SELECTION` replicate seeds `47, 61, 79` per `DEVELOPMENT` cell and `selection_sampling_class = "TAIL"` with `10,000` completions/run on `OPEN-DEV:RHO075` and `OPEN-DEV:RHO092`), plus three derived phase execution manifests (`derive_phase_campaign_config`): (1) `configs/nvidia-campaign-v2-pilot.toml` (`contract_mode = "PILOT_ONLY"`, `9` `DEVELOPMENT` cells on `main7b` including all `4` `E1` `MIX1` marks `P02..P05`, `30` runs: `15` `TRAIN` on `seed=11` + `15` `SELECTION` on `seed=47` + `0` `FINAL`, `6,300` target completions / `6,930` measurement attempts where only `OPEN-DEV:RHO092` on `SELECTION` `seed=47` uses `TAIL = 500` completions and the other `29` runs use `200` completions, `warmup_min = 100`; diagnostic-only pre-development check with explicit `max_seconds`/`max_usd`/attempt ceilings, graceful `PARTIAL` completion status on budget exhaustion, no promised `15–20` minute wall-clock completion, and never eligible for `SELECTION` adequacy certification or model freeze); (2) `configs/nvidia-campaign-v2-dev.toml` (`contract_mode = "DEVELOPMENT"`, `15` `DEVELOPMENT` cells on `main7b`, `135` runs: `54` `TRAIN` + `81` `SELECTION` + `0` `FINAL`, default `318,000` target completions / `349,800` measurement attempts, gate-compatible via `verify_campaign_selection_gate_compatibility` in `analysis/main/evaluate.py`, with post-pilot sample budget finalization before `DEVELOPMENT` freeze); and (3) `configs/nvidia-campaign-v2-final.toml` (`contract_mode = "FINAL"`, `15` `FINAL` cells across `main7b` and `external3b` on seeds `11, 29, 47`, `51` `FINAL` runs, `174,000` target completions / `191,400` measurement attempts, requiring `model_freeze_receipt_sha256` and verified shared calibration reuse via `verify_shared_calibration_reuse` or a pre-`FINAL` `calibration_amendment_receipt` if hardware/runtime drifted). Open-loop nominal rates follow the locked `CAP-CAL` contract $\lambda = \rho_{\mathrm{nom}} \widehat{\lambda}_{\mathrm{cap}}$ (distinct from the isolated `M/G/1` baseline traffic intensity $\rho_{\mathrm{MG1}} = \lambda \mathbb{E}[S_0]$).
- **Release Descriptor:** `environment/nvidia/release.json` (`paper1-nvidia-release-v2`)
- **Workload Asset Bundle (distinct from model weights):** `environment/nvidia/release-assets-v1` (`ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b`)
- **Model Weights Root (distinct from workload assets):** `/workspace/models/qwen2.5-v1` (verified via `/workspace/models/qwen2.5-v1/prepared-assets-receipt.json`)
- **Upstream vLLM Base Image:** `vllm/vllm-openai:v0.25.0`
  - **Multi-Arch Index Digest:** `sha256:fc56161ee42a011aeee78b65d0a81b6683c7d04402fd40503d14d4d6c98f07cb`
  - **Linux/amd64 Platform Digest (`Dockerfile FROM`):** `sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97`
  - **Pinned vLLM Git Commit:** `702f4814fe54fabff350d43cb753ae3e47c0c276`
- **Built Harness Serving Image:** `paper1-nvidia-harness:0.1.0`
  - **Offline Status:** `PENDING_DOCKER_DAEMON_BUILD` / `PENDING_GPU_QUALIFICATION` (never substitute the upstream base image digest as the built harness image digest)
- **Primary Model Pin (`main7b`):** `Qwen/Qwen2.5-7B-Instruct` @ `a09a35458c702b33eeacc393d103063234e8bc28`
- **Secondary Model Pin (`external3b`):** `Qwen/Qwen2.5-3B-Instruct` @ `aa8e72537993ba99e69dfaafa59ed015b17504d1`
- **Current Gate Status:** `G0 SAFE_BLOCKED`, `G2` pending (`G2_DOCKER_IMAGE_BUILD`, `G2_MODEL_WEIGHTS_VERIFICATION`).

---

## Contract-Exact `PILOT_ONLY` Cheat-Sheet & Three-Phase Study Reference

This section provides the contract-exact operational cheat-sheet for the `PILOT_ONLY` diagnostic campaign (`nvidia-campaign-v2-pilot`) and the reference architecture across all study phases, matching bundle v6 ground-truth contracts.

### 1. Three-Phase Campaign Architecture & Exact Run/Sample Budgets

All run and sample budgets exclude warmup completions (for pilot: `warmup_min_completions = 100`, `warmup_max_completions = 200`, `warmup_attempt_ceiling = 220`; for full phases: `warmup_min_completions = 200`, `warmup_max_completions = 400`, `warmup_attempt_ceiling = 440`).

| Campaign Phase | Contract Mode | Config TOML | Target Cells | Runs (Splits & Seeds) | Target Completions | Measured Attempts | Warmup Limits |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `PILOT_ONLY` (`nvidia-campaign-v2-pilot`) | `PILOT_ONLY` | `configs/nvidia-campaign-v2-pilot.toml` | 9 `DEVELOPMENT` cells on `main7b` | `30` runs (`15` `TRAIN` on `seed=11` + `15` `SELECTION` on `seed=47`) | `6,300` | `6,930` | `warmup_min_completions = 100`, `warmup_max_completions = 200`, `warmup_attempt_ceiling = 220` |
| `DEVELOPMENT` (`nvidia-campaign-v2-dev`) | `DEVELOPMENT` | `configs/nvidia-campaign-v2-dev.toml` | 15 `DEVELOPMENT` cells on `main7b` | `135` runs (`54` `TRAIN` + `81` `SELECTION` across seeds `11, 29, 47, 61, 79`) | `318,000` | `349,800` | `warmup_min_completions = 200`, `warmup_max_completions = 400`, `warmup_attempt_ceiling = 440` |
| `FINAL` (`nvidia-campaign-v2-final`) | `FINAL` | `configs/nvidia-campaign-v2-final.toml` | 15 `FINAL` cells across `main7b` and `external3b` | `51` runs (seeds `11, 29, 47` across `main7b` and `external3b`) | `174,000` | `191,400` | `warmup_min_completions = 200`, `warmup_max_completions = 400`, `warmup_attempt_ceiling = 440` |
| `FULL_STUDY` (`nvidia-campaign-v2-main`) | `FULL_STUDY` | `configs/nvidia-campaign-v2-main.toml` | 30 cells (15 `DEVELOPMENT` + 15 `FINAL`) | `186` runs (`54` `TRAIN` + `81` `SELECTION` + `51` `FINAL`) | `492,000` | `541,200` | `warmup_min_completions = 200`, `warmup_max_completions = 400`, `warmup_attempt_ceiling = 440` |

- **`PILOT_ONLY` (`nvidia-campaign-v2-pilot`):** `30` runs (`15` `TRAIN` on `seed=11` + `15` `SELECTION` on `seed=47`), `6,300` target completions, `6,930` measured attempts (`warmup_min_completions = 100`, `warmup_max_completions = 200`, `warmup_attempt_ceiling = 220`). Diagnostic pre-development execution on `main7b` only. Only `OPEN-DEV:RHO092` on `SELECTION` `seed=47` uses `TAIL = 500` completions; the remaining `29` runs use `200` completions.
- **`DEVELOPMENT` (`nvidia-campaign-v2-dev`):** `135` runs (`54` `TRAIN` + `81` `SELECTION` across seeds `11, 29, 47, 61, 79`), `318,000` target completions, `349,800` measured attempts. Covers 15 `DEVELOPMENT` cells on `main7b`, calibrates both `{main7b, external3b}`, and provides data for model fitting, selection, and adequacy verification.
- **`FINAL` (`nvidia-campaign-v2-final`):** `51` runs (seeds `11, 29, 47` across `main7b` and `external3b`), `174,000` target completions, `191,400` measured attempts. Covers 15 `FINAL` cells, executed only after inter-phase CPU model freeze.
- **`FULL_STUDY` (`nvidia-campaign-v2-main`):** `186` runs, `492,000` target completions, `541,200` measured attempts across all 30 cells.

### 2. Locked Hardware & Infrastructure Contract

Strictly enforced by `configs/nvidia-campaign-v2-*.toml` and preflight verification:
- **GPU Accelerator:** `1x NVIDIA A100 SXM 80 GB` (`NVIDIA_A100_SXM_80GB`). Alternative GPU architectures, consumer GPUs, or 48 GB accelerator models are strictly **not** valid substitutes for the locked contract.
- **Host Compute & Memory:** Minimum `16 vCPU` and `64 GB RAM`.
- **Storage Volumes:** Minimum `80 GB container disk` (root partition) plus minimum `200 GB persistent volume` mounted at `/workspace`.

### 3. Image Tag, Subcommands, and `O01`–`O13` Boundaries for `PILOT_ONLY`

- **Harness Image Tag:** Built harness serving image is `paper1-nvidia-harness:0.1.0`, built via `environment/nvidia/build-release.sh` emitting `/workspace/release-build-receipt.json`.
- **Workstation Steps (`O01`–`O02`):** Run locally on the researcher's macOS workstation:
  - `O01`: `paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline`
  - `O02`: Package transfer bundle using `package_release_transfer_bundle(repo_root=..., out_dir=...)`.
- **Remote Host Setup (`O03`–`O05`):**
  - `O03`: Remote host transfer, enter `/opt/paper1`, source `session.env`, and destination descriptor verification (`paper1ctl release-check --descriptor-only --offline`). Then lock G2 weight digests before building the Docker harness image (`bash environment/nvidia/build-release.sh --out-dir /workspace/nvidia-build --receipt-out /workspace/release-build-receipt.json`); the build receipt must bind the post-lock descriptor.
  - **Weight Locking:** Advance Gate `G1` to `G2` by scanning and locking model weight SHA-256 digests into `release.json` using `python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" lock-weights --release "${PAPER1_RELEASE_MANIFEST}" --assets-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}"`.
  - `O04`: Full-weight materialization uses `paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" --require-full-weights` (never invoking the input helper script for asset preparation, as `prepare-operator-inputs.py` only provides `stage`, `candidate-main`, `init-campaign`, and `lock-weights`; asset preparation is handled exclusively by `paper1ctl`).
  - `O05`: Verify Layer-2 build receipt and full weights via `paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_BUILD_RECEIPT}" --require-full-weights --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline`.
- **Phase Campaign Preflight (`O06`):**
  - Initialize the phase campaign directory using `prepare-operator-inputs.py init-campaign` prior to preflight:
    ```text
    export PAPER1_CAMPAIGN_ID="nvidia-campaign-v2-pilot"
    python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" init-campaign \
      --campaign "${PAPER1_CAMPAIGN_ID}" \
      --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
      --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT}" \
      --release "${PAPER1_RELEASE_MANIFEST}"
    paper1ctl preflight \
      --campaign "${PAPER1_CAMPAIGN_ID}" \
      --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
      --release "${PAPER1_RELEASE_MANIFEST}"
    ```
- **Execution & Capture (`O07`–`O10`):**
  - `O07`: Prepare `qualify` stage inputs via `prepare-operator-inputs.py stage --campaign "${PAPER1_CAMPAIGN_ID}" --scope qualify ...`, human review/authorization, then `paper1ctl qualify`.
  - `O08`: Prepare `estimate` stage inputs via `prepare-operator-inputs.py stage --campaign "${PAPER1_CAMPAIGN_ID}" --scope estimate ...`, human review/authorization, then `paper1ctl estimate`.
  - `O09`: Prepare candidate main manifest via `prepare-operator-inputs.py candidate-main --campaign "${PAPER1_CAMPAIGN_ID}" ...`, human approvals, then `paper1ctl freeze`.
  - `O10`: Main pilot capture via `paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --manifest "${PAPER1_MAIN_AUTH}" --release "${PAPER1_RELEASE_MANIFEST}"`, followed by `paper1ctl status` and `paper1ctl verify --measurement-only`.
- **Teardown, Export & Closeout (`O11`–`O13`):**
  - `O11`: `paper1ctl stop-owned` to stop harness processes, then `paper1ctl export --destination "${PAPER1_EXPORT_DEST_DIR}"`.
  - `O12`: Secure transfer of `.tar` and `.SHA256SUMS` to local workstation via `rsync`, then local `paper1ctl verify-copy`.
  - `O13`: Mandatory human billing termination in provider console.

### 4. Strict Calibration Reuse Boundary

- **Pilot Non-Reusability:** `PILOT_ONLY` qualification/calibration is **never** reusable for `DEVELOPMENT` or `FINAL` (enforced by code: `cannot reuse PILOT_ONLY qualification/calibration for DEVELOPMENT or FINAL`). `PILOT_ONLY` is diagnostic and sample-restricted; its capacity estimates and skeleton schedules cannot serve as trust anchors for science campaigns.
- **Allowed Shared Calibration Reuse:** Shared calibration reuse (`--reuse-calibration-from`) is permitted **only** from `DEVELOPMENT` (`nvidia-campaign-v2-dev`) to `FINAL` (`nvidia-campaign-v2-final`), gated by `verify_shared_calibration_reuse` (or a pre-`FINAL` `calibration_amendment_receipt` if hardware/runtime drifted).

### 5. Explicit Budget Authorization Ceilings & Mandatory Billing Closeout

- **Rental Ceilings in `session.env`:** `session.env` defaults to `PAPER1_MAX_RENTAL_SECONDS=14400` and `PAPER1_MAX_RENTAL_USD=25.0`.
- **Pilot Scope Ceilings:** Setting `max_seconds = 3600` and `max_usd = 25.0` for `PILOT_ONLY` requires passing `--max-seconds 3600` and `--max-usd 25.0` explicitly into the authorization preparation commands (`qualify`, `estimate`, `candidate-main` / `main-authorization.json`). These limits serve as an automated execution guardrail on collection; they do not guarantee that Docker daemon build, weights download, calibration probes, and all pilot runs will complete within 1 hour wall-clock time.
- **Mandatory Post-Capture Billing Termination:** Cloud providers bill continuously for active GPU instances regardless of whether Python scripts or harness processes are running. The watchdog and `stop-owned` never invoke cloud provider APIs. Before leaving the machine, the operator must execute the sequence:
  1. `paper1ctl stop-owned` (stops background vLLM and harness processes)
  2. `paper1ctl export` (packages quiescent campaign archive)
  3. `rsync` `.tar` + `.SHA256SUMS` to local workstation
  4. `paper1ctl verify-copy` (verifies archive integrity and emits copy receipt)
  5. **`O13`: manually stop/terminate the GPU pod/instance in the provider console to stop billing** while preserving persistent volumes and exported archives until the entire study audit is complete.

### 6. Pre-Pilot and Pre-Development Milestone Tasks

To maintain rigorous experimental provenance and avoid unverified expenditures or premature conclusions, the operational workflow and scientific roadmap are decomposed into three concrete pre-pilot tasks and three pre-development tasks:

#### The 3 Pre-Pilot Engineering & Operational Tasks

1. **Pre-Pilot Task 1 (PP-1) — Local Offline Verification & Transfer Bundle v9 Packaging (`O01`–`O02`):**
   - Verify the Layer-1 release descriptor offline (`paper1ctl release-check --descriptor-only --offline`) across all 81 tracked files.
   - Package the transfer bundle into `outputs/releases/2026-11-02-transfer-bundle-v9` via `paper1ctl release-bundle` (or `package_release_transfer_bundle`).
   - Align `environment/nvidia/release-assets-v1` across repository checkouts and worktrees prior to packaging to guarantee identical manifest file counts (149 files) and deterministic `transfer-receipt.json` digests.
   - Self-verify the packaged bundle offline; do NOT overwrite or mutate `transfer-bundle-v8`.

2. **Pre-Pilot Task 2 (PP-2) — Linux/amd64 Docker Image Build Flow & Weight Digest Locking (`O03`–`O05`):**
   - On an authorized Linux/amd64 host with Docker daemon and buildx (outside RunPod container pods which lack Docker daemon / Docker-in-Docker capabilities), advance Gate `G1` to `G2` by running `prepare-operator-inputs.py lock-weights --download` to compute and record SHA-256 digests of all 8 safetensors shards for `main7b` and `external3b` into `release.json`.
   - Build the Docker harness image `paper1-nvidia-harness:0.1.0` using `environment/nvidia/build-release.sh --out-dir /workspace/nvidia-build --receipt-out /workspace/release-build-receipt.json`.
   - Distribute the built image to RunPod (via private OCI registry or `docker load`) and persist `release-build-receipt.json` at `/workspace/release-build-receipt.json` on the persistent volume.
   - Materialize full weights via `paper1ctl prepare-assets --require-full-weights` and clear Gate `G2` via `paper1ctl release-check --receipt /workspace/release-build-receipt.json --require-full-weights --asset-root /workspace/models/qwen2.5-v1 --offline`.

3. **Pre-Pilot Task 3 (PP-3) — RunPod Host Qualification & Preflight Runtime Probing (`O06`):**
   - Initialize the phase campaign directory using `prepare-operator-inputs.py init-campaign` for `nvidia-campaign-v2-pilot`.
   - Run `paper1ctl preflight` on the RunPod GPU Pod, activating genuine Linux evidence collectors in `nvidia_qualification.py`:
     - Inspect physical RAM (`/proc/meminfo`) while respecting container cgroup v1 (`memory.limit_in_bytes`) and cgroup v2 (`memory.max`) quotas.
     - Inspect vCPU allocations (`os.sched_getaffinity`) and cgroup CPU quotas (`cpu.max`, `cpu.cfs_quota_us`/`period_us`), handling unlimited values correctly.
     - Enforce storage capacity $\ge 100\text{ GB}$ prioritizing actual `/workspace` persistent mount over container root `/opt/paper1`.
     - Verify TCP listening ports from `/proc/net/tcp` and `/proc/net/tcp6` (state `0A`) without hardcoded port 22 fallbacks.
     - Query `nvidia-smi` for compute applications while explicitly handling container PID namespaces, missing permissions, and unobservable background processes.
     - Verify materialized model `REVISION` files on disk against pinned release identities, rejecting all symlinks.
     - Separate declared configuration / receipts from observed runtime evidence; never synthesize GPU identity, VRAM, or image digests.

#### The 3 Pre-Development Scientific Decision Tasks

Following completion of the diagnostic `PILOT_ONLY` campaign (`nvidia-campaign-v2-pilot`), audit, and export (`O10`–`O13`), execution MUST halt. The full `DEVELOPMENT` phase (`135` runs, `318,000` completions) must NOT be launched until the following 3 scientific tasks are resolved:

1. **Pre-Dev Task 1 (PD-1) — Systematic Prior Art Comparison Matrix:**
   - Formalize an exhaustive, point-by-point comparative matrix evaluating Paper 1 against existing literature:
     - Yang et al. (WiOpt 2024): request-level stochastic queueing models under continuous batching.
     - Vidur (MLSys 2024): high-fidelity execution simulation and operator-level profiling.
     - LLMServingSim (IISWC 2024): cycle-level and phase-level serving simulation.
     - Proxy sequence-length prediction (2024): early-exit length prediction models.
     - Ramani–Tantawi (2026): fluid and diffusion queue approximations.
     - GAUSS (2026): priority scheduling and SLA guarantees.
   - Distinguish information boundary (input prompt known vs output unknown), queue abstraction, distribution vs mean evaluation, tail p99 predictability, and empirical calibration overhead.

2. **Pre-Dev Task 2 (PD-2) — Workload Validity & Prompt Identity Protocol:**
   - Analyze pilot token length distributions, prompt variation, finish reasons (`NATURAL_EOS`), and output truncation rates.
   - Decide whether the empirical evaluation remains strictly on synthetic controlled prompt distributions or incorporates natural prompt distributions (e.g. ShareGPT / LMSYS).
   - If natural prompts are incorporated: establish strict provenance, licensing, deduplication, and zero-leakage prompt-identity splitting across TRAIN, SELECTION, and FINAL splits before `DEVELOPMENT` freeze.

3. **Pre-Dev Task 3 (PD-3) — Sample Sizing, Tail Precision (p99), and RQ4b Scope Finalization:**
   - Empirically evaluate run-to-run variance and intra-run autocorrelation from pilot telemetry.
   - Audit Effective Sample Size (ESS) and Monte Carlo error specifically for extreme tail percentiles ($p_{99}$) under high load (`OPEN-DEV:RHO092` with `TAIL = 500` pilot samples vs `10,000` production contract).
   - Finalize whether `RQ4b` (cross-model transfer on `external3b`) requires an explicit `DEVELOPMENT` split or remains deferred to post-study work.

## Release Assets v2 / Campaign v3 (Real-Prompt Slice)

This section adds the schema `1.2.0` campaigns (`configs/nvidia-campaign-v3-{pilot,dev,main,final}.toml`) and their workload assets. It does not change any `v1`/`v2` instruction above or below; the `v2` campaigns keep using `release-assets-v1`. Until the real Paper A slice exists, `environment/nvidia/release-assets-v2/manifest.json` is the `AWAITING_SLICE` placeholder, `release-check` reports `workload_assets_v2_status = AWAITING_SLICE`, and every `v3` `init_campaign` refuses.

- **Where the v2 assets live and who builds them.** The `v3` workload assets live in `environment/nvidia/release-assets-v2/` (asset manifest schema `2.1.0`, prompt bank `workloads/prompt-bank-v2.jsonl`, the shipped slice copy in `slice/`, retained tokenizer snapshots in `snapshots/`), and the release descriptor binds them through the `workload_assets_v2` and `phase_campaigns_v3` blocks of `release.json`. The tree is built locally on the Mac, never on the pod, by `paper1ctl build-assets-v3 --config configs/nvidia-campaign-v3-main.toml --slice-dir <slice dir> --snapshots main7b=<dir> external3b=<dir> --out environment/nvidia/release-assets-v2`, and only after workload-plan Tasks 9–11 have produced the frozen slice `p1a-v1` (with `P1A.json` and `mix1-weights.json` in the slice directory). The command replaces only the placeholder, or an already built tree when given `--dropped-from`. After every build, run `scripts/sync_release_hashes.py` so `release.json` (including `workload_assets_v2`) matches the new manifest before any image build. **Python environment on the Mac:** the project `.venv` has no `transformers`, and `build-assets-v3` loads the local tokenizer snapshots to validate the chat template (it raises `LOCAL_TOKENIZER_SNAPSHOT requires an already-installed transformers runtime` otherwise). Run `build-assets-v3`, and `recount-slice` when it is run on the Mac, with `.venv-workload`, the environment that sealed the workload pool (transformers 5.17, pyarrow 26.0.1), from the project directory: `PYTHONPATH=src .venv-workload/bin/python -m paper1.nvidia_commands build-assets-v3 ...` (`<project>/.venv-workload/bin/python`). The transformers version is recorded in `snapshot_inputs` but is not part of the R23 reproduction comparison. Do not install packages for this.
- **INTERIM (Q9) — not for any image (2026-12-09).** For the Mac re-rehearsal of batch plan (iii), the release binds the campaign v4 tree `environment/nvidia/release-assets-v2-i6/` (batch plan I6, manifest schema `2.2.0`) through `workload_assets_v2`; `session.env` (`PAPER1_WORKLOAD_ASSET_ROOT_V2`), `build-release.sh` and the Dockerfile smoke `init-campaign` name that tree. `release-assets-v2/` stays on disk and is copied by `COPY environment/nvidia`; G1 redoes this re-sync officially and keeps one tree in `environment/nvidia`.
- **Tokenizer gate (recount loop at image build).** `build-release.sh` (Linux/amd64 Docker host) runs `paper1ctl recount-slice` inside the image it has just built, offline and CPU only, before any pod rental; it is skipped only while the placeholder is in place. Exit `0` (PASS, no pending drops) is the only outcome that may ship. Exit `3` (REBUILD_REQUIRED) means some prompts no longer fit their bin or exact-fit target under the in-image tokenizer: rebuild locally with `paper1ctl build-assets-v3 ... --dropped-from <out-dir>/recount-manifest.json`, run `scripts/sync_release_hashes.py`, rebuild the image (new out dir) and recount again; repeat until exit `0`. Use a new out dir in every iteration: `recount-manifest.json` is write-once, so a second recount into the same out dir exits `4`. Exit `2` (STOP_R5) means the probe failed, the exact-match rate is below `0.990`, or a cell / exact-fit block falls below its floor: stop, do not ship, and go to R5 (redraw slice `p1a-v2` under a decision record). Exit `4` means the recount refused its input (placeholder or wrong schema, sha mismatch, existing output path, unloadable tokenizer) and wrote no manifest; fix the input, do not reinterpret it as a gate result. Exit `5` from `build-release.sh` means the image loaded for the recount is not the exported image (ruling R24); no recount ran: rebuild the image, do not ship. R5 redraw: `build-assets-v3` replaces only the placeholder, or a tree built from the same slice when rerun as `paper1ctl build-assets-v3 ... --dropped-from <recount-manifest.json>`, so before building from a redrawn slice `p1a-v2`, restore the `AWAITING_SLICE` placeholder `manifest.json` (from git) in an emptied `release-assets-v2/`.
- **Receipt fields.** When the recount ran, the build receipt records `recount_image_id` (must equal the built image id; the script stops if the loaded and exported image ids differ) and `recount_manifest_sha256` (SHA-256 of the recount manifest). Both are null only for a placeholder build. Keep the recount manifest next to the receipt as evidence; never edit either by hand. `release-check --receipt <receipt>` enforces them once `workload_assets_v2_status = ASSETS_BUILT`: a receipt without them (or with `recount_image_id` different from `built_image_id`) leaves pending gate `G2_TOKENIZER_RECOUNT` and `release_ready = false`. The report field `v3_release_ready` is true only with a built tree and that recount bound in the receipt; add `--require-v3` so `release-check` exits `2` unless it is true (it is always false with the placeholder or `--descriptor-only`). Use `--require-v3` before any `v3` pod run; `v2` campaigns keep using plain `release-check`.
- **MIX2 gate (ruling R26, spec §2.4).** `MIX2` cells (`MIX2-RHO075`, `MIX2-RHO092` in `v3` DEVELOPMENT and FINAL) carry `weights_required = "mix2-weights.json"`. That file may only come from the MIX2 freeze record (pre-registered polarized algorithm, run after the pilot / DEVELOPMENT TRAIN E1 `NATURAL_EOS` runs); never create one to get past the gate. Without it, `build_assets` / `build-assets-v3` still build: every MIX2 run is skipped (no inventory rows) and the asset manifest records `mix2_status: "BLOCKED_UNTIL_WEIGHTS"` and the skipped ids in `mix2_blocked_run_ids` (`NOT_REQUIRED` for a campaign without MIX2 cells, `ENABLED` once the weights are in the slice). `verify_assets` re-derives both fields; the pod reproduction check (R23) compares them only for the campaign the shipped tree was built for. `collect` refuses any MIX2 run while the campaign's workload is not `ENABLED` (exit 2, message naming the MIX2 freeze record; the non-MIX2 runs can still be collected by listing them in `run_ids`), and the schedule freeze refuses any row of a blocked run. After the MIX2 freeze record, put `mix2-weights.json` in the slice and rebuild the assets (a new manifest and a new bundle), which lists `mix2_weights_sha256`.
- **DIAG16 is diagnostic only.** The pilot `v3` config has one extra closed-loop cell `DIAG16` (16 clients, `(256, 128)`, `NATURAL_EOS`, `200` completions, seed `11` TRAIN, `diagnostic = true`). It is an early look at whether the running set reaches 16; its data are never used for fitting, selection, Task 12b sample sizes or any claim, and WP5 gate G2 is still evaluated on DEVELOPMENT open-loop cells.
- **On the pod: reproduction, not construction.** For a `v3` campaign, `init_campaign` requires the shipped manifest to be `ASSETS_BUILT`, checks `sha256(slice/slice-manifest.json)` against the shipped binding, rebuilds the workload from the shipped `release-assets-v2/slice/` with the shipped `dropped_prompt_ids` and `dropped_prompt_ids_final`, and compares the result with the shipped manifest (prompt bank sha, slice bindings, weights shas, EMPTY cells, drop lists, and the inventory shas when the campaign is the one the tree was built for). Any mismatch removes the rebuilt workload and refuses; never patch the shipped tree on the pod.
- **FINAL dropped ids.** Drops in the FINAL split are stored apart, under `dropped_prompt_ids_final` (recount manifest and asset manifest), and are used only as rebuild input. They are never printed: the recount summary and the per-cell tables report counts only. Do not copy them into logs, chat or reports. FINAL prompt text is shipped only so FINAL runs can be served.

---

## Step Summary Table (`O01`–`O13`)

| ID | Location / command | Required evidence and exit behavior |
| --- | --- | --- |
| `O01` | Local `release-check --descriptor-only --offline` | Source descriptor only; exit `0` does not authorize live work |
| `O02` | Local stage/transfer helper API | Fresh package path; verify isolated copy before transfer |
| `O03` | Future host package copy/install + `cd` | Explicit human-authorized transport; verify destination bytes |
| `O04` | Future host `prepare-assets` | Pinned full weights/digests; absent model destination; otherwise exit `2` |
| `O05` | Future host `release-check --receipt ... --require-full-weights --asset-root ...` | Real build receipt and full model evidence |
| `O06` | Future host `preflight --release ... --campaign ... --root ...` | Real runtime/ownership/config; valid preflight report |
| `O07` | Input helper stage `qualify` → human authorization → `qualify` | Correct stage/campaign hash and explicit budget |
| `O08` | Input helper stage `estimate` → human authorization → `estimate` | Verified qualification; capacity/deadline/ETA outputs |
| `O09` | Candidate helper → human approvals → `freeze --approvals ...` | Candidate hash unchanged; exact main manifest/schedules |
| `O10` | `collect --manifest ... --release ...`, then `status`, `verify --measurement-only` | Main authorization + frozen main/approvals; do not treat `PARTIAL` as complete |
| `O11` | `stop-owned`, `export --destination NEW_LEAF` | Stop only owned processes, preserve failure evidence, export quiescent state |
| `O12` | Copy `.tar`/`.SHA256SUMS`, local `verify-copy` | Actual paths from exporter; independent receipt outside export |
| `O13` | Human billing closeout | No provider API; no deletion of weights/volume/raw |

---

## Runtime Configuration Contract (`<campaign>/manifest/runtime-config.json`)

To prevent consumer collisions on `asset_root`, the container runtime configuration separates **model weight evidence** (`prepared_assets_receipt`) from **campaign-confined workload definitions** (`workload_dir` and `warmup_schedule_dir`):

- `prepared_assets_receipt`: `/workspace/models/qwen2.5-v1/prepared-assets-receipt.json` (consumed by `_verify_execution_assets_ready`).
- `workload_dir`: `"workload"` (relative to `<campaign_dir>`, populated from `/opt/paper1/environment/nvidia/release-assets-v1`, consumed by `_extract_asset_manifest_config` and `_load_workload_bundles_from_cfg`).
- `warmup_schedule_dir`: `"manifest/schedules-v1"` (relative to `<campaign_dir>`, consumed by `_extract_schedule_dir_config`).
- `model_base_urls`: explicit per-model vLLM OpenAI endpoints (`main7b`, `external3b`) and `condition_urls` for `A`/`B`/`C` qualification.
- `server_pid_by_model` and `ownership_token_by_model`: kernel-verifiable process ownership bindings for `stop-owned`.
- `a_source_manifest_path`, `b_source_manifest_path`, `c_source_manifest_path`: source tree manifests for Condition `A` (unpatched upstream), Condition `B` (patched collector disabled), and Condition `C` (patched collector enabled).
- `admission_log_dir`: `/workspace/campaigns/nvidia-campaign-v1/logs/admission`, paired with real `clock_domain_id` and `client_clock_domain_id` from the host monotonic clock domain.
  Each Condition `C` server start by the harness writes a new trace file there: `admission-<model>-c.jsonl` for the first start of a model, then `admission-<model>-c-2.jsonl`, `-3`, ... (the collector never overwrites an existing trace). Never rename, move or delete these files; `qualify` and `collect` read the file of the server that is running.
- If any live vLLM server or hardware probe prerequisite is absent on the host, the workflow is `BLOCKED` (exit `2`); never inject a synthetic `probe_outputs` dictionary into live execution.

---

## Executable Operator Steps (`O01`–`O13`)

### `O01` — Local Offline Release Descriptor Verification

Verify the Layer-1 source release descriptor locally before staging or transferring any files. Exit `0` confirms source/contract digest integrity only and does not clear `G2` or authorize GPU spend.

<!-- t7-step: O01 -->
```bash
export PAPER1_LOCAL_REPO_ROOT="${PAPER1_LOCAL_REPO_ROOT:-$(pwd)}"
export PAPER1_RELEASE_ROOT="${PAPER1_LOCAL_REPO_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
"${PAPER1_LOCAL_REPO_ROOT}/.venv/bin/paper1ctl" release-check \
  --release "${PAPER1_RELEASE_MANIFEST}" \
  --descriptor-only \
  --offline
```

- **Failure Branch:** If `O01` exits non-zero (`2`), stop immediately; do not stage or transfer unverified source files.

### `O02` — Local Transfer Bundle Packaging & Self-Verification

Package the release transfer bundle into a fresh, non-existent local directory (`PAPER1_LOCAL_TRANSFER_DIR`) and verify the isolated bundle copy with `--descriptor-only --offline`.

<!-- t7-step: O02 -->
```bash
export PAPER1_LOCAL_REPO_ROOT="${PAPER1_LOCAL_REPO_ROOT:-$(pwd)}"
export PAPER1_LOCAL_TRANSFER_DIR="${PAPER1_LOCAL_TRANSFER_DIR:-/tmp/paper1-transfer-bundle-001}"
"${PAPER1_LOCAL_REPO_ROOT}/.venv/bin/python" -c \
  'import os, pathlib; from paper1.nvidia_release import package_release_transfer_bundle; package_release_transfer_bundle(repo_root=pathlib.Path(os.environ["PAPER1_LOCAL_REPO_ROOT"]), out_dir=pathlib.Path(os.environ["PAPER1_LOCAL_TRANSFER_DIR"]))'
"${PAPER1_LOCAL_REPO_ROOT}/.venv/bin/paper1ctl" release-check \
  --release "${PAPER1_LOCAL_TRANSFER_DIR}/bundle/environment/nvidia/release.json" \
  --descriptor-only \
  --offline
```

- **Failure Branch:** If `PAPER1_LOCAL_TRANSFER_DIR` already exists or self-verification fails, choose a fresh path or fix the descriptor mismatch before any remote copy.

### `O03` — Future Host Package Copy/Verify & Working Directory Entry

After explicit human authorization to provision a host, transfer the verified bundle to `/opt/paper1` (or verify the pre-installed `/opt/paper1` tree on the container image where `/opt/paper1-harness-venv/bin` is on `PATH`), enter `/opt/paper1`, source `session.env`, and verify the destination descriptor bytes.

<!-- t7-step: O03 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
paper1ctl release-check \
  --release "${PAPER1_RELEASE_MANIFEST}" \
  --descriptor-only \
  --offline
```

- **Failure Branch:** If destination verification fails (`exit 2`), do not proceed to asset preparation or preflight.

#### Gate G2 Weight-Digest Locking Helper (Staging / Live Host Advance)

Before executing `O04` with `--require-full-weights`, the operator advances `release.json` from Gate `G1` (`weight_file_digests = {}`) to Gate `G2` by scanning and locking SHA-256 digests of downloaded model weights into the release descriptor using `prepare-operator-inputs.py lock-weights`:

```sh
python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" lock-weights \
  --release "${PAPER1_RELEASE_MANIFEST}" \
  --assets-root "${PAPER1_MODEL_ASSET_ROOT}" \
  --hf-cache "${PAPER1_REMOTE_HF_HOME}" \
  --download
```

This helper scans all 8 required model shards (3 for `external3b` and 5 for `main7b`), computes their SHA-256 digests, validates that every digest is a non-empty 64-hex lowercase string, populates `weight_file_digests` in `release.json`, and re-enables strict `HF_HUB_OFFLINE=1`.

The command above is the fresh-host path and downloads missing pinned snapshots.
It requires explicit operator approval for network/storage use. Omit `--download`
only when the complete snapshots are already present in the specified cache.
An incomplete existing workload root is rejected by `init-campaign`; use the
verified transfer bundle, not an asset directory from a bare clone.

**Linux/amd64 Docker Image Build Flow, Weight Locking & RunPod Deployment:**

1. **Weight Digest Locking Precedence:**
   `lock-weights` changes `release.json` by populating `weight_file_digests`. Because `build-release.sh` reads and binds the exact SHA-256 of `release.json` into `release-build-receipt.json`, weight locking MUST be executed BEFORE the Docker harness image is built. Any subsequent edit to `release.json` invalidates the build receipt, requiring an image rebuild.

2. **Dedicated Linux/amd64 Builder Host:**
   Standard RunPod GPU Pods are unprivileged container instances and typically do not run a Docker daemon (`dockerd`) or support nested container builds (Docker-in-Docker). Therefore, the `linux/amd64` Docker image MUST be built on an authorized Linux/amd64 builder host (e.g. CI runner, cloud VM, or host with full Docker daemon and `buildx` access) rather than inside the GPU Pod itself:
   ```sh
   # On authorized Linux/amd64 build host:
   bash "${PAPER1_RELEASE_ROOT}/environment/nvidia/build-release.sh" \
     --out-dir /workspace/nvidia-build \
     --receipt-out /workspace/release-build-receipt.json
   ```
   This script builds `paper1-nvidia-harness:0.1.0` from `environment/nvidia/Dockerfile` on top of upstream `vllm/vllm-openai:v0.25.0` (pinned platform digest `sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97`), isolates harness tooling in `/opt/paper1-harness-venv`, locks patched vLLM in `/usr/bin/python3`, captures the Git commit and built image ID, and writes `release-build-receipt.json`.

3. **Deploying Built Image and Receipt to RunPod:**
   - Push `paper1-nvidia-harness:0.1.0` to a secure private container registry, or save the image archive (`docker save`) and load it onto the RunPod instance runtime.
   - Configure the RunPod GPU Pod to launch with `paper1-nvidia-harness:0.1.0` as its container template, with the persistent storage volume mounted at `/workspace`.
   - Transfer the authentic `release-build-receipt.json` emitted during the build to `/workspace/release-build-receipt.json` on the pod's persistent volume.

4. **RunPod Build Receipt & Running Container Proof (`O05`):**
   In Step `O05`, `paper1ctl release-check` inspects `/workspace/release-build-receipt.json`:
   - It asserts that `built_image_digest` is a valid, non-empty 64-hex SHA-256 string (never substituting upstream base image digests).
   - It validates that `release_descriptor_sha256` in the receipt matches the post-weight-lock `release.json`.
   - In Step `O06`, the runtime probers read `/workspace/release-build-receipt.json` as runtime evidence. `release.json` alone does NOT serve as proof of running container identity.

### `O04` — Future Host Full Model Weights Materialization (`prepare-assets`)

Materialize and verify full model weights (`main7b` and `external3b`) into an absent destination `PAPER1_MODEL_ASSET_ROOT` (`/workspace/models/qwen2.5-v1`) from the local HF cache (`PAPER1_REMOTE_HF_HOME`), writing `/workspace/models/qwen2.5-v1/prepared-assets-receipt.json`. Requires locked `weight_file_digests` in `release.json`.

<!-- t7-step: O04 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
paper1ctl prepare-assets \
  --release "${PAPER1_RELEASE_MANIFEST}" \
  --asset-root "${PAPER1_MODEL_ASSET_ROOT}" \
  --hf-cache "${PAPER1_REMOTE_HF_HOME}" \
  --require-full-weights
```

- **Failure Branch:** If `PAPER1_MODEL_ASSET_ROOT` already exists, or any shard/metadata/license digest is missing or mismatched (`exit 2`), `prepare-assets` refuses to write a ready receipt; do not start `qualify`, `estimate`, `freeze`, or `collect`.

### `O05` — Future Host Layer-2 Build Receipt & Full Weights Gate (`release-check`)

Verify both the Layer-2 container build receipt (`/workspace/release-build-receipt.json`) and the materialized full-weights asset root (`PAPER1_MODEL_ASSET_ROOT`).

<!-- t7-step: O05 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
export PAPER1_BUILD_RECEIPT="${PAPER1_BUILD_RECEIPT:-/workspace/release-build-receipt.json}"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
paper1ctl release-check \
  --release "${PAPER1_RELEASE_MANIFEST}" \
  --receipt "${PAPER1_BUILD_RECEIPT}" \
  --require-full-weights \
  --asset-root "${PAPER1_MODEL_ASSET_ROOT}" \
  --offline
```

- **Failure Branch:** If `release_ready` is `false` (`exit 2`), gate `G2` remains unverified and live GPU execution is blocked.

### `O06` — Future Host Campaign Initialization & Runtime Preflight (`preflight`)

Initialize `<campaign>/workload` from the verified workload asset root (`PAPER1_WORKLOAD_ASSET_ROOT`), write `<campaign>/manifest/runtime-config.json` with distinct `prepared_assets_receipt` and `workload_dir` paths, and execute `paper1ctl preflight`.

<!-- t7-step: O06 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" init-campaign \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT}" \
  --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl preflight \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --release "${PAPER1_RELEASE_MANIFEST}"
```

- **Failure Branch:** If GPU SKU, driver, MIG, free disk, listening ports, foreign GPU PIDs, or model revisions fail (`exit 2`), stop immediately before `qualify`.

### `O07` — Prepare `qualify` Stage Inputs, Human Authorization & Run `qualify`

Run `prepare-operator-inputs.py stage --scope qualify` to emit `<campaign>/manifest/prepared-qualify/stage-manifest.json` and unsigned `authorization.request.json`. Install the validated `qualify` stage manifest into `<campaign>/manifest/stage-manifest.json`. After a human reviews the candidate hash and writes the signed `<campaign>/manifest/qualify-authorization.json` (`schema_version="paper1-nvidia-authorization-v1"`), run `paper1ctl qualify`.

<!-- t7-step: O07 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
export PAPER1_QUALIFY_PREP_DIR="${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify"
export PAPER1_QUALIFY_AUTH="${PAPER1_CAMPAIGN_DIR}/manifest/qualify-authorization.json"
python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" stage \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --scope qualify \
  --release "${PAPER1_RELEASE_MANIFEST}" \
  --max-seconds 3600 \
  --max-usd 5.0 \
  --output-dir "${PAPER1_QUALIFY_PREP_DIR}"
python3 -c \
  'import importlib.util, os, pathlib; spec = importlib.util.spec_from_file_location("prep", os.environ["PAPER1_PREPARE_INPUTS_SCRIPT"]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]), campaign_id=os.environ["PAPER1_CAMPAIGN_ID"], stage_scope="qualify", candidate_stage_manifest=pathlib.Path(os.environ["PAPER1_QUALIFY_PREP_DIR"]) / "stage-manifest.json")'
paper1ctl qualify \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --authorization "${PAPER1_QUALIFY_AUTH}"
```

- **Human Checkpoint:** The operator/supervisor must promote `authorization.request.json` into `${PAPER1_QUALIFY_AUTH}` with `"schema_version": "paper1-nvidia-authorization-v1"` and the exact `manifest_sha256` from `stage-manifest.json`.
- **Failure Branch:** If `qualify` exits `2`, run `O11` (`stop-owned` + `export`) to preserve failure evidence; do not run `estimate`.

### `O08` — Prepare `estimate` Stage Inputs, Archive `qualify` Stage Manifest & Run `estimate`

Run `prepare-operator-inputs.py stage --scope estimate` (which verifies `qualification-report.json` provenance against `release.json` and `preflight-report.json`). Use `install_active_stage_manifest` to archive and rehash the previous `qualify` stage manifest under `<campaign>/manifest/stage-history/qualify-stage-manifest.json` and atomically update `<campaign>/manifest/stage-manifest.json`. After human authorization at `${PAPER1_ESTIMATE_AUTH}`, run `paper1ctl estimate`.

<!-- t7-step: O08 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
export PAPER1_ESTIMATE_PREP_DIR="${PAPER1_CAMPAIGN_DIR}/manifest/prepared-estimate"
export PAPER1_ESTIMATE_AUTH="${PAPER1_CAMPAIGN_DIR}/manifest/estimate-authorization.json"
python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" stage \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --scope estimate \
  --release "${PAPER1_RELEASE_MANIFEST}" \
  --max-seconds 7200 \
  --max-usd 10.0 \
  --output-dir "${PAPER1_ESTIMATE_PREP_DIR}"
python3 -c \
  'import importlib.util, os, pathlib; spec = importlib.util.spec_from_file_location("prep", os.environ["PAPER1_PREPARE_INPUTS_SCRIPT"]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]), campaign_id=os.environ["PAPER1_CAMPAIGN_ID"], stage_scope="estimate", candidate_stage_manifest=pathlib.Path(os.environ["PAPER1_ESTIMATE_PREP_DIR"]) / "stage-manifest.json")'
paper1ctl estimate \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --authorization "${PAPER1_ESTIMATE_AUTH}"
```

- **Failure Branch:** If `estimate` fails (`exit 2`) or capacity is unresolved for either model, stop and export via `O11`; do not proceed to `freeze`.

### `O09` — Prepare Candidate Main Manifest, Human Dual Approvals & Run `freeze`

After the operator writes explicit cost consent at `${PAPER1_COST_APPROVAL}`, run `prepare-operator-inputs.py candidate-main` to compute `candidate-main.json`, `approvals.request.json`, and `main-authorization.request.json`. After the researcher and supervisor inspect `candidate-main.json` and write signed `${PAPER1_HUMAN_APPROVALS}` (`schema_version="paper1-nvidia-approvals-v2"`, containing `researcher_approval` and `supervisor_approval` bound to `candidate-main.json["manifest_sha256"]`), run `paper1ctl freeze`.

<!-- t7-step: O09 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
export PAPER1_COST_APPROVAL="${PAPER1_CAMPAIGN_DIR}/manifest/operator-cost-approval.json"
export PAPER1_CANDIDATE_MAIN_DIR="${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main"
export PAPER1_HUMAN_APPROVALS="${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json"
python3 "${PAPER1_RELEASE_ROOT}/environment/nvidia/prepare-operator-inputs.py" candidate-main \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --cost-approval "${PAPER1_COST_APPROVAL}" \
  --output-dir "${PAPER1_CANDIDATE_MAIN_DIR}"
paper1ctl freeze \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --approvals "${PAPER1_HUMAN_APPROVALS}"
```

- **Human Checkpoint:** Any change to calibration inputs invalidates the candidate `manifest_sha256` and requires fresh human approvals; `freeze` never auto-fills or repairs stale hashes.

### `O10` — Execute Main Capture (`collect`), Inspect `status` & Run `verify --measurement-only`

Note on `collect --manifest`: the `--manifest` flag is validated by `_require_valid_manifest_authorization(..., stage_scope="main")` and must point to the human-signed main authorization file `${PAPER1_MAIN_AUTH}` (`schema_version="paper1-nvidia-authorization-v1"`, `stage_scope="main"`, `manifest_sha256` matching the frozen `<campaign>/manifest/main-manifest.json`), while the frozen `manifest/main-manifest.json` and `manifest/approvals.json` remain at their canonical campaign paths.

`verify --measurement-only` checks measurement-phase schema/count invariants on completed runs only; it does not promote a `PARTIAL` or `FAILED` campaign to `CAPTURE_COMPLETE`.

<!-- t7-step: O10 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
export PAPER1_MAIN_AUTH="${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json"
paper1ctl collect \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --manifest "${PAPER1_MAIN_AUTH}" \
  --release "${PAPER1_RELEASE_MANIFEST}"
paper1ctl status \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl verify \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --measurement-only
```

- **Failure Branch:** If `collect` stops early due to budget ceiling, server error, or interruption (`exit 2`), partial artifacts and ledger state remain on disk; proceed to `O11` (`stop-owned` + `export`) to preserve partial evidence honestly.

#### First-Run Raw-Evidence Gate (`PILOT_ONLY`, during `O10`; release v13)

`collect` commits runs one at a time. A run is committed when its `bundle.json` exists at `${PAPER1_CAMPAIGN_DIR}/raw/<run_id>/bundle.json` (written last, after the `evidence/` sidecars). As soon as the first pilot run is committed, open a second shell on the pod (same `cd`, `source session.env` and `export` lines as the `O10` block), pick that run's bundle directory (oldest `bundle.json`) and check it with the harness venv:

```text
export PAPER1_FIRST_RUN_DIR="$(dirname "$(ls -1tr "${PAPER1_CAMPAIGN_DIR}"/raw/*/bundle.json | head -n 1)")"
test -n "${PAPER1_FIRST_RUN_DIR}" && test "${PAPER1_FIRST_RUN_DIR}" != "." && test -f "${PAPER1_FIRST_RUN_DIR}/bundle.json" || { echo "GATE NOT RUN: no committed run bundle.json under ${PAPER1_CAMPAIGN_DIR}/raw/ yet (PAPER1_FIRST_RUN_DIR='${PAPER1_FIRST_RUN_DIR}'); wait for the first run to commit, then repeat the whole block" >&2; false; } && \
"${PAPER1_HARNESS_VENV:-/opt/paper1-harness-venv}/bin/python" -c 'import json, os, pathlib, sys; from paper1.nvidia_raw_evidence import load_output_texts, verify_run_evidence; d = pathlib.Path(os.environ["PAPER1_FIRST_RUN_DIR"]); r = verify_run_evidence(d); print(json.dumps({"bundle_dir": str(d), "ok": r.ok, "completed_count": r.completed_count, "errors": list(r.errors)})); load_output_texts(d); sys.exit(0 if r.ok else 1)'
```

- If the guard prints `GATE NOT RUN` (no `bundle.json` under `raw/` yet, so the directory would otherwise resolve to `.`), nothing was checked: wait until the first run is committed and repeat the block. Never run the `python -c` line on its own.
- Copy the printed JSON line (`bundle_dir`, `ok`, `errors`) verbatim into the run log, whatever the outcome.
- **STOP the campaign** if the command exits non-zero: `report.ok` is `false`, or `load_output_texts` raised (traceback after the JSON line). Interrupt `collect` in its shell (Ctrl-C; the ledger becomes `PARTIAL`, `exit 2`), do not resume it, then follow the Failure Branch above (`O11` `stop-owned` + `export`, `O12`, `O13`). Report `report.errors` to the researcher before any further GPU time.
- `ok: true` means only that the run's raw evidence is intact, complete and reproducible offline; run validity is still the stored `status` / `admission_valid`. The check reads only that one bundle directory; never point it at a `sealed-final/` path.

### `O11` — Stop Owned Processes (`stop-owned`) & Export Atomic Archive (`export`)

Ensure all harness-owned processes are stopped (`stop-owned` verifies PID, PGID, kernel `start_identity`, and `ownership_token`, and never calls provider billing APIs), then export the quiescent campaign into a fresh, non-existent leaf directory `PAPER1_EXPORT_DEST_DIR`.

<!-- t7-step: O11 -->
```bash
export PAPER1_RELEASE_ROOT="/opt/paper1"
cd "${PAPER1_RELEASE_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
export PAPER1_EXPORT_DEST_DIR="${PAPER1_EXPORT_DEST_DIR:-${PAPER1_REMOTE_WORKSPACE}/exports/${PAPER1_CAMPAIGN_ID}-export-001}"
paper1ctl stop-owned \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
paper1ctl export \
  --campaign "${PAPER1_CAMPAIGN_ID}" \
  --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --destination "${PAPER1_EXPORT_DEST_DIR}"
```

- **Expected Output:** Prints a single JSON object (`paper1-nvidia-export-result-v1`) with `archive_path` (`<destination>/<campaign>.tar`), `sums_path` (`<destination>/<campaign>.SHA256SUMS`), and `archive_sha256`. If `PAPER1_EXPORT_DEST_DIR` already exists, `export` fails (`exit 2`) without modifying existing files; retry with a new leaf directory name (`...-export-002`).

### `O12` — Transfer `.tar` + `.SHA256SUMS` to Local Machine & Verify Copy (`verify-copy`)

Copy the `.tar` and `.SHA256SUMS` pair from `PAPER1_EXPORT_DEST_DIR` to a local transfer directory (`PAPER1_LOCAL_EXPORT_COPY_DIR`) using explicit `RUNPOD_SSH_HOST`, `RUNPOD_SSH_PORT`, and `RUNPOD_SSH_KEY_PATH`, then run `verify-copy` writing `PAPER1_LOCAL_COPY_RECEIPT` **outside** the exported archive directory.

<!-- t7-step: O12 -->
```bash
export PAPER1_LOCAL_REPO_ROOT="${PAPER1_LOCAL_REPO_ROOT:-$(pwd)}"
export PAPER1_RELEASE_ROOT="${PAPER1_LOCAL_REPO_ROOT}"
source "${PAPER1_RELEASE_ROOT}/environment/nvidia/session.env"
export PAPER1_LOCAL_EXPORT_COPY_DIR="${PAPER1_LOCAL_EXPORT_COPY_DIR:-${PAPER1_LOCAL_REPO_ROOT}/results/${PAPER1_CAMPAIGN_ID}/exports/export-001}"
export PAPER1_LOCAL_COPY_RECEIPT="${PAPER1_LOCAL_COPY_RECEIPT:-${PAPER1_LOCAL_REPO_ROOT}/results/${PAPER1_CAMPAIGN_ID}/receipts/copy-receipt-001.json}"
mkdir -p "${PAPER1_LOCAL_EXPORT_COPY_DIR}" "$(dirname "${PAPER1_LOCAL_COPY_RECEIPT}")"
rsync -avP -e "ssh -p ${RUNPOD_SSH_PORT} -i ${RUNPOD_SSH_KEY_PATH}" \
  "${RUNPOD_SSH_USER}@${RUNPOD_SSH_HOST}:${PAPER1_REMOTE_WORKSPACE}/exports/${PAPER1_CAMPAIGN_ID}-export-001/${PAPER1_CAMPAIGN_ID}.tar" \
  "${RUNPOD_SSH_USER}@${RUNPOD_SSH_HOST}:${PAPER1_REMOTE_WORKSPACE}/exports/${PAPER1_CAMPAIGN_ID}-export-001/${PAPER1_CAMPAIGN_ID}.SHA256SUMS" \
  "${PAPER1_LOCAL_EXPORT_COPY_DIR}/"
"${PAPER1_LOCAL_REPO_ROOT}/.venv/bin/paper1ctl" verify-copy \
  --archive "${PAPER1_LOCAL_EXPORT_COPY_DIR}/${PAPER1_CAMPAIGN_ID}.tar" \
  --sums "${PAPER1_LOCAL_EXPORT_COPY_DIR}/${PAPER1_CAMPAIGN_ID}.SHA256SUMS" \
  --receipt-out "${PAPER1_LOCAL_COPY_RECEIPT}"
```

- **Expected Output:** Writes and prints a `paper1-nvidia-copy-receipt-v2` JSON object with `"state": "COPY_VERIFIED"`, `"source_campaign_state"` preserved from the verified ledger (`CAPTURE_COMPLETE`, `PARTIAL`, or `FAILED`), and `"provider_termination_performed": false`.
- **Failure Branch:** If `verify-copy` exits `2`, no receipt is written. Do not overwrite existing export directories; re-transfer or export to a fresh destination leaf (`export-002`). If an emergency budget ceiling or host failure forces immediate human billing stop before a verified copy can be recovered, stop billing manually and record the unverified recovery state rather than continuing unbounded spend.

### `O13` — Human Billing Closeout & Evidence Retention

`paper1ctl` never invokes cloud provider billing or pod-termination APIs, and never deletes model weights, persistent volumes, or raw/sealed campaign evidence. After inspecting `${PAPER1_LOCAL_COPY_RECEIPT}` (or recording an emergency budget abort), the human operator stops pod billing manually in the provider console while retaining volumes and raw evidence until full post-campaign audit is complete.

<!-- t7-step: O13 -->
```bash
export PAPER1_LOCAL_REPO_ROOT="${PAPER1_LOCAL_REPO_ROOT:-$(pwd)}"
export PAPER1_LOCAL_COPY_RECEIPT="${PAPER1_LOCAL_COPY_RECEIPT:-${PAPER1_LOCAL_REPO_ROOT}/results/${PAPER1_CAMPAIGN_ID}/receipts/copy-receipt-001.json}"
"${PAPER1_LOCAL_REPO_ROOT}/.venv/bin/python" -c \
  'import json, os, pathlib; receipt = json.loads(pathlib.Path(os.environ["PAPER1_LOCAL_COPY_RECEIPT"]).read_text(encoding="utf-8")); assert receipt["schema_version"] == "paper1-nvidia-copy-receipt-v2" and receipt["state"] == "COPY_VERIFIED" and receipt["provider_termination_performed"] is False; print(json.dumps({"campaign_id": receipt["campaign_id"], "copy_state": receipt["state"], "source_campaign_state": receipt["source_campaign_state"], "human_action_required": "STOP_PROVIDER_POD_BILLING_MANUALLY_WITHOUT_DELETING_VOLUMES_OR_EVIDENCE"}, sort_keys=True))'
```

---

## Post-Copy Offline CPU Evaluation & Table Reproduction Boundary (After O13)

**SELECTION evidence contract (2026-10-29):** `queue_policy.final_schedule_sha256_by_run`
must include the open-arrival SELECTION run digests from the pre-capture frozen schedule
inventory, despite the legacy field name. Do not derive new trust anchors from measured
rows. When the frozen schedule has a warm-up prefix, supply the corresponding
`selection_bundles` (SELECTION only) to both generation and verification below.
The verifier re-executes the deterministic SELECTION simulation and bootstrap and compares
the entire report, including uncertainty policy, predictions and intervals. This costs a
second CPU evaluation; a matching file hash alone is not scientific verification.

Offline statistical modeling (`T8`), queue propagation (`T9`), two-stage hierarchical cluster-block bootstrap uncertainty (`T10`), and reproducible table/figure package generation (`T11`) execute strictly on the local CPU workstation **after** `O12` (`COPY_VERIFIED`) and `O13` (manual billing stop in the provider console) have completed. No statistical fitting, model selection, or figure rendering is ever run on the rented GPU pod.

> **Three-Phase Execution Order & Inter-Phase Pre-`FINAL` Model Freeze Boundary (`DEVELOPMENT` `O13` $\to$ CPU Step 1 $\to$ `FINAL` `O06`–`O13` $\to$ CPU Steps 2–4):**
> Running `paper1ctl freeze` in `O09` freezes the **campaign manifest and concrete request schedules** (`manifest/main-manifest.json`) before live capture (`O10`). It does **not** freeze the statistical analysis models. Under the three-phase study workflow:
> 1. **Phase 1 (`PILOT_ONLY`, `nvidia-campaign-v2-pilot`):** Runs `O06`–`O13` (`30` diagnostic runs on `main7b`). Structurally ineligible for `SELECTION` adequacy certification or pre-`FINAL` model freeze (`extract_development_manifest_provenance` and `verify_final_model_freeze_bundle` reject `contract_mode != "DEVELOPMENT"`).
> 2. **Phase 2 (`DEVELOPMENT`, `nvidia-campaign-v2-dev`):** Runs `O06`–`O13` (`135` `TRAIN`/`SELECTION` runs on `main7b`; `qualify`/`estimate` calibrate both `{main7b, external3b}`).
> 3. **Inter-Phase CPU Fit, Selection & Freeze Gate (Between `DEVELOPMENT` `O13` and `FINAL` `O06`–`O13` — Step 1 below with `run_post_final_evaluation = False`):** Immediately after `DEVELOPMENT` `O12`–`O13` complete and before initializing `FINAL`, unpack the `DEVELOPMENT` archive on CPU, extract and verify `source_phase = "DEVELOPMENT"`, `source_campaign_id`, and `shared_calibration_config_sha256` from the verified `DEVELOPMENT` `manifest/main-manifest.json` via `extract_development_manifest_provenance(campaign_main_manifest)`, fit on `TRAIN`, select and verify adequacy on `SELECTION`, and run `freeze_models` + `write_frozen_model_bundle` + `verify_final_model_freeze_bundle` to produce `frozen-models-main7b/{manifest.json,freeze-receipt.json}`.
> 4. **Phase 3 (`FINAL`, `nvidia-campaign-v2-final`):** Initialize `nvidia-campaign-v2-final` with `--frozen-model-bundle-dir` pointing to `frozen-models-main7b` (and `--reuse-calibration-from` pointing to the `DEVELOPMENT` campaign directory when reusing calibration on an identical hardware/software fingerprint), then execute `O09` (`candidate-main` $\to$ human approvals $\to$ `freeze`), `O10` (`collect` `51` `FINAL` runs), `O11` (`export`), `O12` (`verify-copy`), and `O13` (manual billing stop).
> 5. **Post-`FINAL` CPU Evaluation & Reproduction (After `FINAL` `O13` — Steps 2–4 below):** Once `FINAL` `O12`–`O13` complete and the archive is unpacked and verified on CPU (`verify-copy` receipt), build the evaluator inputs with the v3 adapter (below, "v3 adapter"), then run Steps 2–4 (`evaluate_final_from_files` $\to$ `generate_reproducible_tables_and_figures` $\to$ `reproduce_package_from_files`).

**v3 adapter (2026-11-13, `analysis/adapter/`, spec `docs/plans/2026-11-13-paper1-v3-analysis-adapter-spec.md`).** Collected v3 runs are not in the evaluator's format; nothing else converts them. All commands write once into a new `--out` directory and check `--expected-asset-manifest-sha256` (the asset manifest of the release used for the campaign) before reading any run.
- Before the freeze (Step 1): `python -m analysis.adapter schedule-hashes --splits FINAL` on the FINAL campaign tree (its `qualification/scenario-freeze.json` exists before FINAL collection) and `--splits SELECTION` on the DEVELOPMENT tree; merge both maps into `QueuePolicy.final_schedule_sha256_by_run`.
- After DEVELOPMENT: `python -m analysis.adapter model-rows --splits TRAIN SELECTION --receipt <dev verify-copy receipt>` gives the rows for `fit_length`, `select_service_family`, `fit_s0` and `split_sha256` for the freeze provenance. Freeze the baseline B0 (`token_linear`) beside the winner (`models={"length", "service", "baseline"}`, D-R3); FINAL initialisation (`verify_final_model_freeze_bundle`) accepts the optional `baseline_service_model` key.
- After FINAL: `python -m analysis.adapter final-bundles --receipt <final verify-copy receipt> --frozen-manifest <manifest.json> --freeze-receipt <freeze-receipt.json> --expected-freeze-receipt-sha256 <sha>`; it refuses before reading `sealed-final/` unless the frozen schedule hashes equal this campaign's design, and refuses excluded FINAL runs unless `--allow-excluded-runs` is given. Its `final/{e1,e3,e4,e5}-final.json` are the `final_paths` of Step 2 (place them where Step 2 reads them; for v3 add `e1-final.json`, the E1 H01/H02 FINAL runs).

1. **Inter-Phase Development-Only Analysis Model Fit, Selection, Adequacy Generation/Verification & Freeze (`T8`–`T10`, Executed Between `DEVELOPMENT` `O13` and `FINAL` `O06`–`O13`):**
   - Fit the capped discrete-time hazard length model (`fit_length` on `TRAIN`), all parametric request-level `Model A` candidate service-time families (`token_linear`, `lognormal`, `gamma`, `weibull`, `lognormal_q`, `gamma_q`, `weibull_q` via `fit_service` / `select_service_family` on `TRAIN` and `SELECTION` splits only), and isolated $S_0$ (`fit_s0` on `SEQUENTIAL` `TRAIN` rows with $C_{\text{adm}} = 1, Q_{\text{adm}} = 0$).
   - Verify the unpacked `DEVELOPMENT` `manifest/main-manifest.json` via `extract_development_manifest_provenance(campaign_main_manifest)` to extract and lock the three mandatory `DEVELOPMENT` study provenance fields (`source_phase == "DEVELOPMENT"`, `source_campaign_id`, and `shared_calibration_config_sha256`) into `selection_provenance_bound`.
   - Generate (via `evaluate_selection_adequacy` using the queueing pipeline's distributional predictions `simulate_scenario_serial`/`simulate_scenario_state` via `build_queue_scenario`, exact online mixture quantiles `_online_mixture_quantile` for `coverage_80` and `coverage_90` evaluated separately via `_evaluate_coverage_metric`, separate per-deadline checks via `_evaluate_deadline_metric`, true block-resampled statistics via `_RunT10Data` and verified source record completion counts, and cell-by-cell operating region evaluation across `declared_operating_region`) and verify (via `verify_selection_adequacy_report`) the hash-anchored `SELECTION` pipeline adequacy report (`results/nvidia-campaign-v1/selection-adequacy-main7b.json`, `schema_version="paper1-selection-adequacy-v1"`, checked against `expected_selection_adequacy_sha256`). Verification binds the canonical `TRAIN` and `SELECTION` dataset hashes (`train_split_sha256`, `selection_split_sha256`), the exact fitted model digest (`fitted_model_sha256` via `compute_fitted_model_sha256` over `winning_model` weights/dispersion/samples, `length_model` weights/moments, and `s0_identity_payload(s0_fit)`, in addition to `winning_family`), exact `SELECTION` `selection_run_ids` ($\ge 3$ clusters), `queue_policy.to_payload()`, non-empty `declared_operating_region` with verified cell-by-cell adequacy (`cell_adequacy` covering every declared operating region specification), predictive `pipeline_abstraction` (`"Q1-serial"` or `"Q1-state"`, rejecting `"DIAGNOSTIC_ONLY_NOT_PREDICTIVE"`), frozen `deadlines_s`, frozen `UncertaintyPolicy` thresholds (§16: mean $\le 10\%$, p95 $\le 15\%$, p99 $\le 20\%$ with tail relative half-width $\le 0.20$ and $\ge 10{,}000$ completions/run on tail cells, per-deadline error $\le 0.05$, separate $80\%$ and $90\%$ coverage within $\pm 0.05$, residual rule), measured point values (`observed_point`, `predicted_point`) and reconstructed `IntervalSummary` uncertainty intervals re-classified via `classify_interval` / `combine_metric_labels` across all six §16 pipeline targets (`mean_latency`, `p95_latency`, `p99_latency`, `deadline_completion_probability`, `calibration_coverage`, `residual_diagnostics`), and overall `adequacy_decision == "ADEQUATE_IN_DECLARED_REGION"`. Never proceed to `freeze_models` or `FINAL` on bare `{"status": "PASS"}` labels, diagnostic replay (`"DIAGNOSTIC_ONLY_NOT_PREDICTIVE"`), mismatched fitted-model/dataset hashes, or service-time CRPS alone.
   - Evaluate the optional iteration-level `Model B` escalation gate on `SELECTION` without fabricating comparative evidence: if `selection_evidence` is not supplied (`None`), do **not** copy `Model A` CRPS into `Model B` or call `check_model_b_escalation_gate`; record `model_b_status = "NOT_EVALUATED"` and proceed only because `Model A`'s verified `SELECTION` adequacy artifact passed. When `selection_evidence` is supplied, run `check_model_b_escalation_gate(selection_evidence, policy=uncertainty_policy)`: halt before `freeze_models` / `FINAL` if `decision == "ESCALATION_SUPPORTED"` (`escalate_to_model_b == True`), and preserve `"INCONCLUSIVE"` with its explicit limitation flags (never reinterpreting `escalate_to_model_b == False` under `"INCONCLUSIVE"` as `"NOT_SUPPORTED"`).
   - Freeze the canonical `v2` analysis model manifest (`freeze_models`) binding the `T10` evaluation policy (`QueuePolicy`, `UncertaintyPolicy`, `CrpsPolicy`, `S0` identity, verified `DEVELOPMENT` manifest provenance, verified `SELECTION` adequacy, and `Model B` status in `selection_provenance`, plus analysis source digests), atomically write the frozen model bundle on disk via `write_frozen_model_bundle(manifest, model_bundle_dir)` to emit `manifest.json` (`manifest_path`) and `freeze-receipt.json` (`receipt_path`), and verify the bundle via `verify_final_model_freeze_bundle` **before** initializing or dispatching `FINAL` (`O06`–`O13`) or opening any `FINAL` bundle (`E3`, `E4`, `E5`).
   - **`RQ4b` (calibrated 3B transfer) is deferred for the `v2` campaign (decision `docs/decisions/2026-11-01-paper1-methodology-revisions.md`, D9):** `nvidia-campaign-v2-dev` contains no `external3b` `DEVELOPMENT` cells, and 3B capacity probes are not a service-time development dataset. Only `RQ4a` (`ZERO_SHOT`, frozen `main7b` manifest) is in scope; the `RQ4b` row stays `PENDING_CALIBRATED_3B_EVIDENCE`. Never fit, select, or recalibrate any model on `E5 FINAL`. Reinstating `RQ4b` requires adding `external3b` `DEVELOPMENT` cells before `FINAL`, then fitting a separate 3B manifest exclusively on that split (`selection_provenance.model_id == "external3b"`, `selection_provenance.split_isolation == "EXTERNAL3B_DEV_ONLY_NO_E5_FINAL"`) and freezing it via `write_frozen_model_bundle` before opening `E5 FINAL`.
2. **Post-`FINAL` Offline Sealed `FINAL` Evaluation (`T9`–`T10`, `evaluate_final_from_files`, Executed After `FINAL` `O13`):**
   - Run `evaluate_final_from_files(manifest_path, receipt_path, final_paths, *, expected_receipt_sha256) -> EvaluationReport`, which verifies `manifest.json` and `freeze-receipt.json` against `expected_receipt_sha256` (`load_frozen_model_bundle`) **before** opening any file in `final_paths`, and returns the in-memory `EvaluationReport` (`schema_version="paper1-final-evaluation-report-v3"`). (`evaluate_final_from_files` does not accept `expected_manifest_sha256` or `output_dir`, and does not write tables or figures directly.)
3. **Atomic Evaluation Package Generation (`T11`, `generate_reproducible_tables_and_figures`):**
   - Pass the returned `EvaluationReport` to `generate_reproducible_tables_and_figures(report, output_dir)` to atomically publish `tables/`, `figures/`, `reports/nvidia-v1/evaluation_report.json` (+ `SHA256SUMS`), and `reports/nvidia-remediation-v2/` into a fresh, non-existent `output_dir`.
4. **Trust-Anchored Single-Command CPU Package Reproduction (`T11`, `reproduce_package_from_files`):**
   - Regenerate all tables (`rq1_to_rq4_summary.{json,md,tex}`, `queue_strata.{json,md}`, `adequacy_cells.{json,md}`, `residual_diagnostics.{json,md}`) and `figures/response_time_summary.svg` from a verified `v3` evaluation report on disk using an external trust anchor (`expected_report_sha256` + `expected_manifest_sha256`, or a verified `anchor_receipt_path` + `expected_anchor_receipt_sha256`):

```python
import hashlib
import json
from pathlib import Path
from analysis.main.evaluate import (
    check_model_b_escalation_gate,
    compute_fitted_model_sha256,
    evaluate_final_from_files,
    evaluate_selection_adequacy,
    generate_reproducible_tables_and_figures,
    reproduce_package_from_files,
    verify_selection_adequacy_report,
)
from analysis.main.length_model import fit_length
from analysis.main.service_model import (
    FreezeContext,
    UncertaintyPolicy,
    build_default_feature_policy,
    build_t10_evaluation_policy,
    compute_analysis_source_digests,
    deadlines_s_from_calibration_grid_ms,
    fit_s0,
    fit_service,
    freeze_models,
    s0_identity_payload,
    select_service_family,
    write_frozen_model_bundle,
)
from paper1.nvidia_evidence import (
    extract_development_manifest_provenance,
    verify_final_model_freeze_bundle,
)

# Step 1 (Inter-Phase CPU Gate Between DEVELOPMENT O13 and FINAL O06-O13):
# Fit on TRAIN, select Model A across all parametric request-level families on SELECTION
# (including _q queue-state-conditioned families), extract DEVELOPMENT provenance
# (source_phase, source_campaign_id, shared_calibration_config_sha256) from the verified
# DEVELOPMENT main-manifest.json, produce/verify the hash-anchored SELECTION pipeline adequacy
# artifact (§16), evaluate the optional Model B gate, and freeze + verify the analysis model
# bundle BEFORE initializing FINAL or opening any FINAL bundle.
length_model = fit_length(train_records)
selection_report = select_service_family(
    train_records,
    selection_records,
    families=(
        "token_linear",
        "lognormal",
        "gamma",
        "weibull",
        "lognormal_q",
        "gamma_q",
        "weibull_q",
    ),
    length_model=length_model,
)
s0_fit = fit_s0(
    train_records,
    winning_family=selection_report.winning_family,
    length_model=length_model,
)
actual_train_split_sha256 = hashlib.sha256(
    json.dumps(
        list(train_records),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
).hexdigest()
actual_selection_split_sha256 = hashlib.sha256(
    json.dumps(
        list(selection_records),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
).hexdigest()
expected_fitted_model_sha256 = compute_fitted_model_sha256(
    selection_report,
    length_model,
    s0_fit,
)
campaign_main_manifest = json.loads(
    Path("results/nvidia-campaign-v1/unpacked/manifest/main-manifest.json").read_text(
        encoding="utf-8"
    )
)
dev_manifest_provenance = extract_development_manifest_provenance(
    campaign_main_manifest
)
# O2 (deadline-grid binding, signed 2026-11-13): main7b calibration grid, ms / 1000.0 exactly
main7b_grid_ms = campaign_main_manifest["scenario_freeze"]["deadline_grids_ms"]["main7b"]
frozen_deadlines_s = deadlines_s_from_calibration_grid_ms(main7b_grid_ms)
deadline_source = {
    "model_id": "main7b",
    "deadline_grid_ms": [float(v) for v in main7b_grid_ms],
    "scenario_freeze_sha256": str(campaign_main_manifest["scenario_freeze_sha256"]),
}
uncertainty_policy = UncertaintyPolicy()
expected_selection_run_ids = sorted({str(r["run_id"]) for r in selection_records})
selection_adequacy_path = Path("results/nvidia-campaign-v1/selection-adequacy-main7b.json")
if globals().get("build_selection_adequacy_from_selection") is True:
    generated_adequacy_payload = evaluate_selection_adequacy(
        selection_records,
        selection_report=selection_report,
        length_model=length_model,
        s0_fit=s0_fit,
        queue_policy=queue_policy,
        uncertainty_policy=uncertainty_policy,
        deadlines_s=frozen_deadlines_s,
        train_split_sha256=actual_train_split_sha256,
        selection_split_sha256=actual_selection_split_sha256,
        fitted_model_sha256=expected_fitted_model_sha256,
        declared_operating_region=globals().get(
            "declared_operating_region",
            ("E2:CONCURRENCY_CAP:C=1..8", "E3:POISSON_RHO:rho=0.40..0.75"),
        ),
        selection_bundles=globals().get("selection_bundles"),
    )
    selection_adequacy_path.parent.mkdir(parents=True, exist_ok=True)
    selection_adequacy_path.write_text(
        json.dumps(generated_adequacy_payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )
if not selection_adequacy_path.is_file():
    raise RuntimeError(
        f"Missing verifiable SELECTION adequacy report artifact: {selection_adequacy_path}"
    )
actual_selection_adequacy_sha256 = hashlib.sha256(
    selection_adequacy_path.read_bytes()
).hexdigest()
if (
    globals().get("build_selection_adequacy_from_selection") is True
    and globals().get("expected_selection_adequacy_sha256") is None
):
    expected_selection_adequacy_sha256 = actual_selection_adequacy_sha256
selection_adequacy = json.loads(selection_adequacy_path.read_text(encoding="utf-8"))
verify_selection_adequacy_report(
    selection_adequacy,
    actual_selection_adequacy_sha256=actual_selection_adequacy_sha256,
    expected_selection_adequacy_sha256=expected_selection_adequacy_sha256,
    selection_records=selection_records,
    selection_report=selection_report,
    length_model=length_model,
    s0_fit=s0_fit,
    queue_policy=queue_policy,
    uncertainty_policy=uncertainty_policy,
    deadlines_s=frozen_deadlines_s,
    actual_train_split_sha256=actual_train_split_sha256,
    actual_selection_split_sha256=actual_selection_split_sha256,
    expected_fitted_model_sha256=expected_fitted_model_sha256,
    selection_provenance=selection_provenance,
    selection_bundles=globals().get("selection_bundles"),
)
declared_region = list(selection_adequacy["declared_operating_region"])
selection_evidence = globals().get("selection_evidence")
if selection_evidence is None:
    model_b_status = "NOT_EVALUATED"
    model_b_limitation = (
        "MODEL_B_NOT_EVALUATED_PROCEEDING_ON_VERIFIED_MODEL_A_SELECTION_ADEQUACY"
    )
else:
    escalation_gate = check_model_b_escalation_gate(
        selection_evidence,
        policy=uncertainty_policy,
    )
    gate_decision = str(escalation_gate["decision"])
    if gate_decision == "ESCALATION_SUPPORTED" or escalation_gate["escalate_to_model_b"]:
        raise RuntimeError(
            "Model B escalation gate triggered on SELECTION; record docs/decisions/ "
            "escalation and E6 iteration-level freeze before opening FINAL"
        )
    if gate_decision == "INCONCLUSIVE":
        model_b_status = "INCONCLUSIVE"
        model_b_limitation = (
            "MODEL_B_GATE_INCONCLUSIVE_PROCEEDING_ONLY_ON_VERIFIED_MODEL_A_SELECTION_ADEQUACY:"
            + ",".join(str(f) for f in escalation_gate.get("flags", ()))
        )
    elif gate_decision == "NOT_SUPPORTED":
        model_b_status = "NOT_SUPPORTED"
        model_b_limitation = "NONE_MODEL_B_BELOW_ESCALATION_THRESHOLD"
    else:
        raise RuntimeError(f"Unexpected Model B escalation gate decision: {gate_decision!r}")
selection_provenance_bound = {
    **dict(selection_provenance),
    "source_phase": dev_manifest_provenance["source_phase"],
    "source_campaign_id": dev_manifest_provenance["source_campaign_id"],
    "shared_calibration_config_sha256": dev_manifest_provenance[
        "shared_calibration_config_sha256"
    ],
    "train_split_sha256": actual_train_split_sha256,
    "selection_split_sha256": actual_selection_split_sha256,
    "fitted_model_sha256": expected_fitted_model_sha256,
    "selection_adequacy_report_path": str(selection_adequacy_path),
    "selection_adequacy_report_sha256": actual_selection_adequacy_sha256,
    "model_a_selection_adequacy": str(selection_adequacy["adequacy_decision"]),
    "declared_operating_region": list(declared_region),
    "pipeline_abstraction": str(selection_adequacy["pipeline_abstraction"]),
    "model_b_status": model_b_status,
    "model_b_limitation": model_b_limitation,
}
source_file_digests, dependency_lock_sha256 = compute_analysis_source_digests()
freeze_context = FreezeContext(
    feature_policy=build_default_feature_policy(),
    selection_provenance=selection_provenance_bound,
    source_file_digests=source_file_digests,
    dependency_lock_sha256=dependency_lock_sha256,
    evaluation_policy=build_t10_evaluation_policy(
        deadlines_s=frozen_deadlines_s,
        queue_policy=queue_policy,
        uncertainty_policy=uncertainty_policy,
        deadline_source=deadline_source,
    ),
    s0_identity=s0_identity_payload(s0_fit),
    crps_policy=selection_report.crps_policy,
)
frozen_manifest = freeze_models(
    # D-R3: the B0 baseline (token_linear on the same TRAIN rows) is frozen beside the winner
    {
        "length": length_model,
        "service": selection_report.winning_model,
        "baseline": fit_service(train_records, "token_linear"),
    },
    selection_report,
    freeze_context=freeze_context,
)
freeze_bundle = write_frozen_model_bundle(
    frozen_manifest,
    Path("results/nvidia-campaign-v1/frozen-models-main7b"),
)
verify_final_model_freeze_bundle(
    manifest_path=Path("results/nvidia-campaign-v1/frozen-models-main7b/manifest.json"),
    receipt_path=Path("results/nvidia-campaign-v1/frozen-models-main7b/freeze-receipt.json"),
    expected_shared_calibration_config_sha256=dev_manifest_provenance[
        "shared_calibration_config_sha256"
    ],
    expected_receipt_sha256=str(freeze_bundle["receipt_sha256"]),
)

# Steps 2-4 (Executed After FINAL O12-O13 Complete; set run_post_final_evaluation=False
# when running Step 1 at the inter-phase boundary between DEVELOPMENT O13 and FINAL O06-O13):
if globals().get("run_post_final_evaluation", True):
    # Step 2: Evaluate sealed FINAL bundles using the frozen DEV-only model manifest and receipt
    report = evaluate_final_from_files(
        Path("results/nvidia-campaign-v1/frozen-models-main7b/manifest.json"),
        Path("results/nvidia-campaign-v1/frozen-models-main7b/freeze-receipt.json"),
        [
            # the adapter's final/{e3,e4,e5}-final.json placed here (v3: add final/e1-final.json, H01/H02)
            Path("results/nvidia-campaign-v1/unpacked/sealed-final/e3-final.json"),
            Path("results/nvidia-campaign-v1/unpacked/sealed-final/e4-final.json"),
            Path("results/nvidia-campaign-v1/unpacked/sealed-final/e5-final.json"),
        ],
        expected_receipt_sha256=str(freeze_bundle["receipt_sha256"]),
    )

    # Step 3: Atomically render tables/, figures/, and reports/ into a fresh output_dir
    package_paths = generate_reproducible_tables_and_figures(
        report,
        Path("results/nvidia-campaign-v1/eval-v3"),
    )

    # Step 4: Single-command trust-anchored CPU reproduction from verified evaluation_report.json
    expected_report_sha256 = hashlib.sha256(
        package_paths["evaluation_report_json"].read_bytes()
    ).hexdigest()
    reproduce_package_from_files(
        package_paths["evaluation_report_json"],
        Path("results/nvidia-campaign-v1/reproduced-v3"),
        reproduction_mode="STRICT_VERIFIED_V3",
        expected_report_sha256=expected_report_sha256,
        expected_manifest_sha256=str(freeze_bundle["manifest_sha256"]),
    )
```

| Stage / Condition | Required Operator Action | Allowed Offline CPU Action | Billing & Retention Rule |
| --- | --- | --- | --- |
| `O01`–`O05` (`release-check` / `prepare-assets`) failure (`exit 2`) | Stop before `preflight`; fix release or asset root into a fresh path | None (`G2` unverified) | Do not start paid GPU collection; preserve existing files |
| `O06`–`O09` (`preflight` / `qualify` / `estimate` / `freeze`) failure (`exit 2`) | Run `O11` (`stop-owned` + `export` to fresh leaf) and `O12` (`verify-copy`) | Inspect exported qualification/calibration failure logs only | Stop pod billing manually (`O13`) after `COPY_VERIFIED`; retain volume and logs |
| `O10` (`collect`) stops early (`PARTIAL` or `FAILED`, `exit 2`) | Run `O11` (`stop-owned` + `export`) and `O12` (`verify-copy`); `verify --measurement-only` exits `2` | Audit partial ledger/bundle integrity; do not promote `PARTIAL` to `CAPTURE_COMPLETE` or `G5` | Stop pod billing manually (`O13`) after `COPY_VERIFIED`; never delete raw/sealed data |
| `DEVELOPMENT` `O10`–`O13` complete (`CAPTURE_COMPLETE` + `COPY_VERIFIED` + manual billing stop, pre-`FINAL`) | Confirm `"state": "COPY_VERIFIED"` and `"provider_termination_performed": false` | Run Step 1 (`run_post_final_evaluation = False`): verify `DEVELOPMENT` `main-manifest.json` (`extract_development_manifest_provenance`), fit on `TRAIN`, select & verify adequacy on `SELECTION`, run `freeze_models` + `write_frozen_model_bundle` + `verify_final_model_freeze_bundle` to unlock `FINAL` | Provider pod stopped manually by human operator before CPU model freeze; retain persistent backup and raw archive |
| `FINAL` `O10`–`O13` complete (`CAPTURE_COMPLETE` + `COPY_VERIFIED` + manual billing stop) | Confirm `"state": "COPY_VERIFIED"` and `"provider_termination_performed": false` | Run Steps 2–4: `evaluate_final_from_files` $\to$ `generate_reproducible_tables_and_figures` $\to$ `reproduce_package_from_files(..., reproduction_mode="STRICT_VERIFIED_V3")` | Provider pod stopped manually by human operator; retain persistent backup and raw archive |

## Build-environment rules added on 2026-11-16 (after the first real build attempt)

These rules exist because three defects stayed hidden until an image was actually built: a pinned base-image digest that is not on the registry, a patch hunk that only BSD `patch` on macOS accepts, and a build-time check that needs a GPU driver library.

- **Every step of the Dockerfile is validated inside the image or on Linux, never on macOS.** In particular, a patch dry-run counts only when run with GNU `patch` and `-F 0` inside the base image (`docker run --rm --network none --entrypoint /bin/bash <base image by digest> …`). `tests/test_vllm_patch_and_image_identity.py` keeps the structural cause (unequal leading and trailing context in a hunk) from returning, but it does not replace the in-image dry-run.
- **An external tag or digest is pinned only after a real pull of it succeeded.** `build-release.sh` pulls the base image and the `uv` image by their pinned digests before the build and stops with exit `6` if either pull fails; the build receipt records both pulls under `digest_pulls`, and `release-check` reports `G2_BASE_IMAGES_PULLED_BY_DIGEST` as pending for a receipt without a complete record.
- **The image identity is checked by value before the patch is applied.** Step 1 of the Dockerfile requires `vllm._version.__commit_id__ == "gdd10e03f9"` (the published `v0.25.0` image holds a wheel built from the parent of the tag commit `702f4814…`; the difference is one docs commit touching a docstring and a type annotation in two files that the release does not ship) and requires the 24 shipped `vllm/` files to be byte-identical to `inputs/upstream/vllm-0.25.0-702f4814-source`. Either mismatch stops the build.
