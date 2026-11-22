# Pass-2f image build (2026-11-22): evidence

Built on the researcher's Mac (Docker Desktop 29.4.0, linux/amd64 under emulation) with
`scripts/build_with_prepull.sh --out-dir ~/paper1-builds/pass2f-2026-11-22/out-build`. That script
runs the timed by-digest pre-pull, then `environment/nvidia/build-release.sh` unchanged.

- Source: commit `720cbdcf7242b151ed3c26dd6dd6bb046bfa4c38`. Its working tree differed only in
  `graphify-out/`, which is outside the build context (`working-tree-at-build.txt`).
- The build was approved on the condition that T8 passed. T8 passed on `9e64e45`
  (`docs/evidence/t8-gate-2026-11-22b/`); `720cbdc` adds only that evidence folder, and the release
  digest is unchanged.
- No GPU, no rental, no weight download.
- **Not pushed.** A push needs its own approval.

## Build

| Item | Value |
|---|---|
| Built image, manifest digest (linux/amd64; receipt `built_image_digest`) | `sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` |
| Image config digest (`image.iid`, receipt `built_image_id`) | `sha256:c6097fdb5cd4b91db534a6ae2fbd48fb10d79a3b9cd749c72ad7c598b1a149b3` |
| Loaded image in the local store (`image-loaded.iid`; manifest list with the attestation) | `sha256:d9f048e442db1999cb7e99d8cc2b24a2d35acdcec351a16b932aa8866e1447fa`, tag `paper1-nvidia-harness:0.1.0` |
| OCI archive `.tar.zst`, SHA-256 | `2d3f9733520e0ddc5c3451a64761ccd9dbf7e3704ef0af684b2083b19179a85d` (8.32 GiB) |
| Base images, by digest (`digest-pulls.json`) | vLLM `e1c1ff1a…3f97`, uv `031ddbc7…8e2d`; both were already in the local store, so the pre-pull skipped them |
| Release descriptor SHA-256 (receipt, and in the image) | `93aa54ac6cde8d1b4dc155956a076c963747f8f46705bf169f0c04f2c955b3a1` (93 tracked files) |
| Build code SHA-256 (receipt, and in the image) | `82a1793c963bbfe414a9ba1979ce96fd113122ad56cec696b4c3eaa067ebba52` |
| Tokenizer gate R0–R4 (upstream Python, `--network none`) | `PASS`: exact-match rate 1.0, no dropped or pending prompt; recount manifest SHA-256 `c46d6936…9965` |
| Wall time | attempt 2: 19:27:53–19:42:32 UTC (about 15 min) |

**Attempt 1 failed after 33 s** (`build-attempt1-failed.log.gz`):
- `uv sync --frozen` could not download the pinned `tqdm==4.70.1`, because the peer closed the TLS
  connection without `close_notify`. This was a transient network error.
- Nothing was changed. Attempt 2 ran the same command on the same commit into a fresh output
  directory, and succeeded.

## Inside the image (`in-image/in-image-release-proof.txt`, read-only, `--network none`)

- `sha256sum environment/nvidia/release.json` = `93aa54ac…b3a1`. `paper1ctl release-check
  --descriptor-only`: `descriptor_verified` true, 93 files, no error, rc 0. Build code `82a1793c…`.
- `uv 0.6.6`; `paper1ctl resolve-unconfirmed-stop --help` works; `paper1` is the harness venv's copy.
- **The pass-2f changes are present:**
  - the open-file gate on qualify, estimate and collect, with required 2304;
  - `raise_open_file_limit` and the runtime record;
  - the v4 allowlist (13 init keys; signed-optional `outstanding_cap` and `max_outstanding_requests`);
  - the refused GPU environment variables;
  - the CLI-path schema gate.
- In the Docker Desktop container, `ulimit -n` is 1048576 soft and hard. This is not the Runpod
  value; C3 of the rental guide and the T9 rerun record that.

## What this image adds over 2e (`e4c8867c…`, release `dd44037e…`)

- `6f61c6f`: open-file limit raised; fail-closed `OPEN_FILE_LIMIT_TOO_LOW`; `open_files_soft` and
  `open_files_hard` in server start events.
- `772cef2`: `outstanding_cap` / `max_outstanding_requests` must equal the signed TOML.
- `7526678`: v4 runtime-config allowlist (`RUNTIME_CONFIG_KEY_NOT_ALLOWED`); preflight runs the v4
  validation.
- `30ed031`: v4 preflight refuses GPU-loosening environment variables; every preflight record
  carries `paper1_environment`.
- `9e64e45`: CLI-path `RUNTIME_CONFIG_V4_SCHEMA_MISSING`.

## Next

1. Push to the private repo `tuanquang1811/paper1-nvidia-harness`. This needs a separate approval,
   and the researcher runs `docker login` / `docker logout`.
2. Then repoint the Runpod template `iqohd78gsq` to the new digest.
3. Then rerun T9 on a CPU pod to the end of the chain (new pod; the weights download again).
4. Then fill the guide's C0/C1/B6 fields from this file.
