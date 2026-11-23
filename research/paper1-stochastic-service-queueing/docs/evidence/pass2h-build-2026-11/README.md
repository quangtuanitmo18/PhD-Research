# Pass-2h image build (2026-11-23): evidence

Built on the researcher's Mac (Docker Desktop 29.4.0, linux/amd64 under emulation) with
`scripts/build_with_prepull.sh --out-dir ~/paper1-builds/pass2h-2026-11-23/out-build`. That script
runs the timed by-digest pre-pull, then `environment/nvidia/build-release.sh` unchanged.

- Source: commit `5878ec797aee393d67dc4dde891c9f4353e7e468`. Its working tree differed only in
  `graphify-out/` and `.DS_Store`, which are outside the build context (`working-tree-at-build.txt`).
- The build was approved in chat as the step after T8 ("… prepare assets → T8 --gate → build 2h
  (no push) → report"). T8 passed on `6ad1408` (`docs/evidence/t8-gate-2026-11-23b/`); `5878ec7` adds
  only that evidence folder, and the release digest is unchanged.
- No GPU, no rental, no weight download.
- **Not pushed.** A push needs its own approval.

## Build

| Item | Value |
|---|---|
| Built image, manifest digest (linux/amd64; receipt `built_image_digest`) | `sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` |
| Image config digest (`image.iid`, receipt `built_image_id`) | `sha256:9a76ad77640adf88d94fb0738ca03d266679f255d903dbaaa292a06e66c9eedc` |
| Loaded image in the local store (`image-loaded.iid`; manifest list with the attestation) | `sha256:6d379de86bfda351e49b5a3e3c727715827d5aac75f20c5e2245ed1fac48e151`, tag `paper1-nvidia-harness:0.1.0` |
| OCI archive `.tar.zst`, SHA-256 | `6443c9909c00683658b1d4717d251d35bfd5d3d6e6bf2197edea157b72ad92a1` (8.32 GiB) |
| Base images, by digest (`digest-pulls.json`) | vLLM `e1c1ff1a…3f97`, uv `031ddbc7…8e2d` (both pulled by digest, 18:54:03Z / 18:54:08Z) |
| Release descriptor SHA-256 (receipt, and in the image) | `f054e2a93a26c3ff4ab1df5c9597178421e6e40e3d83916e35f21aa6a017be2c` (93 tracked files) |
| Build code SHA-256 (receipt) | `211402854d61d65609a3f6a3d8166d13110d7e5230395c0761fc3a7b62854639` |
| Tokenizer gate R0–R4 (upstream Python, `--network none`) | `PASS`: exact-match rate 1.0, no dropped or pending prompt; recount manifest SHA-256 `e6858270…070a`. It differs from 2g's only in `image_id` (diffed) |
| Wall time | 18:53:56–19:07:29 UTC (about 14 min), first attempt |

## Inside the image (`in-image/in-image-release-proof.txt`, `--network none --read-only`, script `in-image/check.py`)

- `sha256sum environment/nvidia/release.json` = `f054e2a9…be2c`. `paper1ctl release-check
  --descriptor-only`: rc 0, 93 files, no missing or mismatched file, `release_ready` true.
- `uv 0.6.6`; `paper1` is the harness venv's copy.
- The installed `nvidia_runtime`, `nvidia_commands`, `nvidia_campaign` and `nvidia_rehearsal`
  modules have the same SHA-256 as the worktree at `5878ec7` (prefixes in the proof's first line).
- **The 2f and 2g items are still present** (open-file gate, refused GPU variables, v4 allowlist,
  W-e reason codes, lifecycle-server stop, budget scope, fresh rehearsal budget).
- **The pass-2h changes are present:**
  - D-1: `TERMINATING_SIGNALS` = SIGTERM, SIGHUP; `SignalTerminated` is a `KeyboardInterrupt`;
    `terminating_signals_raise`, `received_terminating_signal`,
    `BudgetWatchdog.interrupt_active_worker`; the commands wrap qualify/estimate/collect
    (`_with_terminating_signals`, message names `stop-owned`); the campaign checks the signal at each
    run boundary and writes the ledger from `watchdog.persist()`;
  - G-1: `EXPORT_WORKLOAD_MANIFEST` and the two measurement inventories, with the chain check
    (`_verify_export_workload_chain`, `_frozen_workload_manifest_pin`);
  - W-1: `WARMUP_RULE` names W-1 (at least 10 per-token times in each of the first and last 50
    dispatched); `engine_warmth_window_counts` recorded on the result and in the failure detail.
- Not in the image, by design (as in 2g): `analysis/preregistered/` (the report and diagnostics run
  on the Mac, guide C8R7) and `tests/` (the pod's unit tests run from the `/workspace/t3` copy,
  CPU-pod sheet §11). The check script reports them as absent.
- In the Docker Desktop container, `ulimit -n` is 1048576 soft and hard. This is not the Runpod
  value; C3 of the rental guide checks it on the pod.

## What this image adds over 2g (`478acd92…`, release `8ab788a6…`)

- `c3c38be`: D-1 signal-controlled stop and G-1 workload inventory in the export (T9 on 2g).
- `6ad1408`: W-1 measurability per window (signed amendment 738e78f).

## Next

1. Push to the private repo `tuanquang1811/paper1-nvidia-harness`. This needs a separate approval,
   and the researcher runs `docker login` / `docker logout`. Mark 2g SUPERSEDED after the push.
2. Then repoint the Runpod template `iqohd78gsq` to the new digest.
3. Then rerun T9 on a CPU pod to the end of the chain, as CPU-pod sheet §11 lists (needs its own go).
