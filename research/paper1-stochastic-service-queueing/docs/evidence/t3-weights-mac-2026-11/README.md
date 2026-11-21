# T3 weights on the Mac (2026-11-21): download and real prepare-assets

Approved in chat (option A of the T3 review). Weights live outside the repository.

| Step | Result |
|---|---|
| `hf download` Qwen/Qwen2.5-7B-Instruct `--revision a09a35458c702b33eeacc393d103063234e8bc28` into `~/paper1-builds/hf-weights/` | rc 0, 507 s |
| `hf download` Qwen/Qwen2.5-3B-Instruct `--revision aa8e72537993ba99e69dfaafa59ed015b17504d1` | rc 0, 237 s |
| cache size | 20 GB |
| real `paper1ctl prepare-assets --release environment/nvidia/release.json --asset-root ~/paper1-builds/assets-qwen2.5-v1 --hf-cache ~/paper1-builds/hf-weights --require-full-weights` | rc 0, **29 s** (copy and hash of about 20 GB): `verified`, `full_weights_ready` and `execution_ready` true; no mismatch (`prepare-assets.json`) |
| independent check (plain `hashlib`, not harness code) of the 8 weight files against `release.json` `models.*.weight_file_digests` | **8/8 match**, 8.5 s |
| `REVISION` files | main7b `a09a3545…`, external3b `aa8e7253…`, equal to `release.json` |

Note on the download: the first attempt with `hf` 1.14 hung on its Xet transfer (0 % CPU for 18 minutes,
empty Xet log), while plain HTTPS to huggingface.co worked. The retry used `HF_HUB_DISABLE_XET=1`,
i.e. plain HTTPS. Same revisions, same files.

**Not yet measured:** hashing time inside the amd64 image (emulated on this Mac). It will be reported at the
image run of T3.
