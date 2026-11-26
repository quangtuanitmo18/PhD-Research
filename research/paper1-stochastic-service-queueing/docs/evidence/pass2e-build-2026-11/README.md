# Pass-2e image build (2026-11-22) — evidence

Build log kept verbatim as `build.log.gz`. Built on the researcher's Mac (Docker Desktop 29.4.0, linux/amd64 under emulation) with
`environment/nvidia/build-release.sh --out-dir ~/paper1-builds/pass2e-2026-11-22/out-build`. Source:
commit `37fb9c643354f26bd405c7f81b28c94c2ca3eea6`, whose working tree differed only in `graphify-out/`
(outside the build context; see `working-tree-at-build.txt`). The build was pre-approved on the
condition that T8 passed. T8 passed on that commit (`docs/evidence/t8-gate-2026-11-22/`). No GPU, no
rental, no weight download. **Not pushed at the time of this file**: push needs its own approval.

## Build

| Item | Value |
|---|---|
| Built image, manifest digest (linux/amd64; receipt `built_image_digest`) | `sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` |
| Image config digest (`image.iid`, receipt `built_image_id`) | `sha256:2941f3f5099d99d14326901b7c646394aedbbebddf8d15f129516e967df3ee50` |
| Loaded image in the local store (`image-loaded.iid`; manifest list with the attestation) | `sha256:d6f8b142430b068230b25b61acffac239facb12a7c798b976cdde0147ed4c70b`, tag `paper1-nvidia-harness:0.1.0` |
| OCI archive `.tar.zst`, SHA-256 | `1624fa3b3fe8bc342fdc53e5ef1a5135debf08ca7fa08cf3bee79caa553ff3c5` (8.32 GiB) |
| Base images, pulled by digest (`digest-pulls.json`) | vLLM `e1c1ff1a…3f97`, uv `031ddbc7…8e2d` |
| Release descriptor SHA-256 (receipt, and in the image) | `dd44037e8c3158a3aaedecf63b05e94359130f2a06a8babc078cb91150a3b553` (93 tracked files) |
| Build code SHA-256 (receipt) | `d3e5ed14bb60f650d1cfb1e01a37e75ffd3c5c16cc5f5f187d44b8a1451258a2` |
| Tokenizer gate R0–R4 (upstream Python, `--network none`) | `PASS`: exact-match rate 1.0, no dropped or pending prompt; recount manifest SHA-256 `6a592ce4…1681` |

**Wall time 31 198 s (8.7 h).** Almost all of it was the by-digest pull of the uv image from ghcr.io,
which hung from 01:44 until about 10:11 MSK; the Mac may also have slept in that time. This is the
same pull that timed out twice in the pass-2d build. The build itself took about 13 minutes. No code
or input changed while it waited.

## Inside the image (`in-image/in-image-release-proof.txt`, read-only, `--network none`)

- `sha256sum environment/nvidia/release.json` = `dd44037e…b553`.
- `release-check --descriptor-only --offline`: `descriptor_verified` true, `verified_file_count` 93,
  no error.
- `uv 0.6.6` at `/usr/local/bin/uv`, so the CPU-pod sheet's P3 works without its fallback.
- `paper1ctl resolve-unconfirmed-stop --help` works (signed note U1–U7).
- `paper1.nvidia_runtime.LIFECYCLE_DEFAULT_PORT` = 8000; `paper1` is the harness venv's installed
  copy.

## What this image carries (pass 2e)

D1–D5 (runtime config sources), M1–M5 (vLLM metric names), T4 (servers stopped on exit), T5 (serving
hash checked), T6 (hourly rate), T11 (no silent refusal), and:
- the qualify and estimate failure records;
- the second-source and default-only refusals;
- the NaN-safe capacity digest;
- `resolve-unconfirmed-stop` (U1–U7).

## Next

1. Push (separate approval).
2. Then T9 on the CPU pod (`docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md`).
3. Then the guide's C0/C1/B6 fields are filled from this file (C0 release `dd44037e…`, receipt
   path `docs/evidence/pass2e-build-2026-11/release-build-receipt.json`, C1 template after push).
