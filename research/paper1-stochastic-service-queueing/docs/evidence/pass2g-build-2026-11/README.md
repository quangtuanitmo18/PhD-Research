# Pass-2g image build (2026-11-23): evidence

Built on the researcher's Mac (Docker Desktop 29.4.0, linux/amd64 under emulation) with
`scripts/build_with_prepull.sh --out-dir ~/paper1-builds/pass2g-2026-11-23/out-build`. That script
runs the timed by-digest pre-pull, then `environment/nvidia/build-release.sh` unchanged.

- Source: commit `d94f7d7bc183d793be3daf4b32ac1e28eb25cc7e`. Its working tree differed only in
  `graphify-out/`, which is outside the build context (`working-tree-at-build.txt`).
- The build was approved in chat as the step after T8 ("T8 → build 2g → push (my approval) → T9").
  T8 passed on `f0f4b42` (`docs/evidence/t8-gate-2026-11-23/`); `d94f7d7` adds only that evidence
  folder, and the release digest is unchanged.
- No GPU, no rental, no weight download.
- **Not pushed.** A push needs its own approval.

## Build

| Item | Value |
|---|---|
| Built image, manifest digest (linux/amd64; receipt `built_image_digest`) | `sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` |
| Image config digest (`image.iid`, receipt `built_image_id`) | `sha256:7cc1f90539134175da3d7e92df76e09831efcae461cf06db27a5757d0085f140` |
| Loaded image in the local store (`image-loaded.iid`; manifest list with the attestation) | `sha256:b8999d47f58a23b63707a1b063f14d12b50c019c005a2ce618eaff36e6695980`, tag `paper1-nvidia-harness:0.1.0` |
| OCI archive `.tar.zst`, SHA-256 | `16c19002a229affb781f51edc9f395605e75f24ce72b6aeb51e67be84e7081d4` (8.32 GiB) |
| Base images, by digest (`digest-pulls.json`) | vLLM `e1c1ff1a…3f97`, uv `031ddbc7…8e2d` (both pulled by digest, 12:23:24Z / 12:23:26Z) |
| Release descriptor SHA-256 (receipt, and in the image) | `8ab788a6938a0b400b924ace8161d940e37e03048b512f6fdd4915335952fdb8` (93 tracked files) |
| Build code SHA-256 (receipt) | `bea2f0bd23a6ce17c4fbe7a852b9337598827392ca69d7f724498700dba32ac1` |
| Tokenizer gate R0–R4 (upstream Python, `--network none`) | `PASS`: exact-match rate 1.0, no dropped or pending prompt; recount manifest SHA-256 `84cfe2a5…a7ab`. It differs from 2f's `c46d6936…` only in `image_id` (diffed) |
| Wall time | attempt 3: 12:23:22–12:37:01 UTC (about 14 min) |

**Attempts 1 and 2 failed after about 30 s and 14 s** (`build-attempt1-failed.log.gz`,
`build-attempt2-failed.log.gz`):
- both at the by-digest pull of `ghcr.io/astral-sh/uv`, with `EOF` from `https://ghcr.io/v2/…`;
- Docker Hub answered normally in the same runs;
- this is a network failure between Docker Desktop and ghcr.io, not a code failure.

The researcher fixed the network. Attempt 3 then ran the same command on the same commit into a
fresh output directory. Nothing in the repository changed between attempts.

## Inside the image (`in-image/in-image-release-proof.txt`, `--network none --read-only`, script `in-image/check.py`)

- `sha256sum environment/nvidia/release.json` = `8ab788a6…fdb8`. `paper1ctl release-check
  --descriptor-only`: rc 0, 93 files, no missing or mismatched file, `release_ready` true.
- `uv 0.6.6`; `paper1` is the harness venv's copy.
- The installed `nvidia_runtime`, `nvidia_commands`, `nvidia_campaign` and `nvidia_rehearsal`
  modules have the same SHA-256 as the worktree at `d94f7d7`.
- **The 2f changes are still present:**
  - the open-file gate and `raise_open_file_limit`;
  - the refused GPU environment variables;
  - the v4 allowlist (13 init keys; signed-optional `outstanding_cap` and `max_outstanding_requests`).
- **The pass-2g changes are present:**
  - W-e: `WARMUP_RULE`, warmth ratio 1.5, 10 per-token samples minimum, and both W-e reason codes;
  - `warmup_failure_detail`;
  - the lifecycle-server registry and `stop_lifecycle_servers`, and `STOP_OWNED_INCOMPLETE`;
  - the budget scope (`authorization_elapsed_seconds`, `by_authorization`);
  - the fresh rehearsal budget (`pilot-provenance`).
- In the Docker Desktop container, `ulimit -n` is 1048576 soft and hard. This is not the Runpod
  value (1024 soft); C3 of the rental guide checks it on the pod.

## What this image adds over 2f (`dbf7e1fb…`, release `93aa54ac…`)

- `9375062`: no vLLM server outlives its command (T9 D2/D3/F2); warm-up failures record their numbers.
- `c6d79ef`: budget scope per authorization, fresh rehearsal budget (signed note B1–B4). The sign
  helper's cost print is a Mac-side script, not in the image.
- `f0f4b42`: warm-up rule W-e (signed note).

## Next

1. Push to the private repo `tuanquang1811/paper1-nvidia-harness`. This needs a separate approval,
   and the researcher runs `docker login` / `docker logout`. Mark 2f SUPERSEDED after the push.
2. Then repoint the Runpod template `iqohd78gsq` to the new digest.
3. Then rerun T9 on a CPU pod to the end of the chain (needs its own go).
