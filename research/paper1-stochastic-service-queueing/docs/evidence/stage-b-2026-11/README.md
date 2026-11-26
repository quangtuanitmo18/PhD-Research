# Stage B on a real pod (2026-11-19/20) — evidence

Runpod pod, Secure Cloud, on-demand, **1 × NVIDIA RTX 4000 Ada Generation** (driver
595.112.07, 48 vCPU visible, 251 GB RAM, x86_64), template `paper1-harness-2c` (id
`xjgz7nwe0v`): image `tuanquang1811/paper1-nvidia-harness@sha256:ef3fcd7f…2d9f` (pass 2c),
80 GB container disk, 200 GB volume disk at `/workspace` (Runpod mounts it from its own
network filesystem, `mfs#euro-4.runpod.net`). Pod created and operated by the researcher in the
console and over SSH; B5 (second run), B7 and B8 were run by Claude Code over SSH at the
researcher's request (2026-11-20). No A100; nothing of the pilot was run.

Gate B is **passed**.

| Step | Result |
|---|---|
| Registry pull of the private image by digest | pod started from it |
| SSH over exposed TCP, key from the secret `PUBLIC_KEY` | works (entrypoint wrote `authorized_keys`) |
| B1 `session.env` with the pilot campaign id | as expected |
| B2 host facts | `paper1ctl` and `hf` found in the harness venv |
| B4 `hf download` of both models at the pinned revisions | done (researcher); about 21 GB |
| B5 `prepare-assets --hf-cache` | first run **FAILED**: `MISSING_METADATA_FILE:<model>:REVISION` for both models (see deviation below); weight digests 8 of 8 equal to the pinned ones already in that run. After the deviation: exit 0, `FULL_WEIGHTS_READY`, both models verified, revisions read back as pinned, 2 min 51 s (`b5b-*`, `prepared-assets-receipt.json`) |
| B7 `release-check --receipt … --require-full-weights` | exit 0, `release_ready` true, `v3_release_ready` true, no error, no pending gate, 92 files, descriptor `a05eadc3…d4d6` (`b7.json`) |
| B8 trial `init-campaign nvidia-campaign-v4-pilot` (to `/tmp`) | exit 0 (`b8.json`) |

## Deviation: the `REVISION` file (operator step, approved in chat 2026-11-20)

The release pins a metadata file `REVISION` per model (the revision id and a newline; 41 bytes;
SHA-256 `0ea063dd…7a76` for 7B, `702c40b8…dec7` for 3B). A Hugging Face cache snapshot never
contains such a file, and `prepare-assets --hf-cache` does not create it, so this path could not
succeed with any real cache. It had only been exercised with an empty cache.

Applied on the pod, before the second B5 run: the file written into each snapshot directory with
`printf '%s\n' <pinned revision> > …/snapshots/<pinned revision>/REVISION`; `sha256sum` gave
exactly the two pinned digests. `prepare-assets` then copied it and checked it against the
pinned digest like every other file; no pinned value and no measurement path changed.

To do before DEV (not for the pilot): make `prepare-assets` write `REVISION` itself when it
materialises from the snapshot directory of the pinned revision, with a test, in the next image
build. Until then the operator guide carries the manual step.

A first attempt of the second run failed at once with `paper1ctl: command not found`
(`b5-prepare-assets.err`): a non-interactive SSH shell does not read the image's
`/etc/profile.d/paper1-env.sh`. Nothing was copied; the rerun sourced that file first.

## Schedule digests on a real x86-64 host

Decision record of D1/D2, §10, asked whether a real x86-64 host gives the same schedule bits as
the emulated image on the Mac. It does:

| File | This pod | Image emulated on the Mac | Mac (arm64) |
|---|---|---|---|
| `measurement-open-skeleton.jsonl` | `669e597140e9…9739` | `669e597140e9…` | `8f5f27590ff9…` |
| `warmup-open-skeleton.jsonl` | `395160b7aaf1…c544` | `395160b7aaf1…` | `9e6713fb0422…` |
| workload `manifest.json` | `bc037f72bc92…cf3b` | `bc037f72bc92…cf3b` | — |

So the last-bit difference is a Mac (arm64) effect; x86-64 builds agree with each other.

Not done here: anything that needs an A100 (preflight thresholds, qualify, estimate, freeze on
real calibration, collect).
