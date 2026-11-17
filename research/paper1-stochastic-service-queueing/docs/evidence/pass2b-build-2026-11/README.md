# Pass-2b image build (2026-11-17) — evidence

Rebuilt on the researcher's Mac (Docker Desktop, linux/amd64 under emulation) under the
pass-2 approval and conditions, after the model weight digests were pinned (option W-b,
approved in chat on 2026-11-17). No GPU, no rental, no weight download. The only source
difference from pass 2 that enters the image is `environment/nvidia/release.json` (weight
digests) and the files synced with it; the workload tree, the tokenizer inputs and the two
base images are the same. Files here are copies of the build outputs under
`~/paper1-builds/pass2b-2026-11-17/`; the OCI archive stays there.

The build ran from the working tree on top of `6c02c47` before the commit that carries this
folder; `release.json` at build time had SHA-256 `d19a4fa5…4e86`, the same as in that commit.

| Item | Value |
|---|---|
| Image, manifest digest (linux/amd64) | `sha256:9ed0453e6cb1d6724255fb552609dd252a9393f9bb0ca3b69ad871fe2b7c184c` |
| Image, config digest (`image.iid`) | `sha256:0ec236170e5ae7dbb89be61e6e1ec7f96a1080500e7003eb486027303e60c56d` |
| OCI archive `.tar.zst`, SHA-256 | `4a96d304dd32623840733ab6e23a79fae5b64a641748913e01e75571da523766` |
| Base image, pulled by digest | `vllm/vllm-openai@sha256:e1c1ff1a…3f97` at 2026-11-16T21:40:32Z |
| uv image, pulled by digest | `ghcr.io/astral-sh/uv@sha256:031ddbc7…8e2d` at 2026-11-16T21:40:34Z |
| Release descriptor SHA-256 | `d19a4fa527812511b045c30bc8fc97000e3b3c46b83ca1faed5b3fda50854e86` (92 tracked files) |
| Shipped tree manifest SHA-256 | `52741e4b539b639a318e2cca1659601fd42479045981678934ef11e6ef6fdb33` (unchanged) |
| R24 | the loaded image, inspected by the id of `image-loaded.iid`, is `sha256:9ed0453e…184c` = the exported manifest digest |
| Tokenizer gate R0–R4, in this image, `--network none` | `PASS`: 71 656 of 71 656 prompts with the same count (slice 70 074 + exact-fit 1 582); no pending drop; transformers 5.13.0, tokenizers 0.22.2 |
| Gate manifest | SHA-256 `741afe84fff7a5883c9727cbf2bef4973da2f5a694f551a36d559fc64b40cde8`; `image_id` = the config digest above |
| `verify_release_and_receipt` | `release_ready` true, `v3_release_ready` true, both by-digest pulls recorded |

## Weight digests (W-b)

`lock-weights --from-hf-metadata` (`lock-weights-receipt.json`): four metadata calls to the
Hugging Face API, no weight bytes downloaded. For each model the SHA-256 of every shard is
the LFS object id at the pinned commit; the index file was downloaded and hashed here.

| Model | Revision | Shards | Bytes |
|---|---|---|---|
| `Qwen/Qwen2.5-7B-Instruct` | `a09a35458c702b33eeacc393d103063234e8bc28` | 4 | 15 231 271 888 |
| `Qwen/Qwen2.5-3B-Instruct` | `aa8e72537993ba99e69dfaafa59ed015b17504d1` | 2 | 6 171 926 992 |

These values are "as published at the pinned revision", not "as hashed on this machine".
The pod hashes the downloaded bytes against them at O04 and stops on any mismatch.

## Supersedes

The pass-2 image `sha256:9189ced0…98fa` (`docs/evidence/pass2-build-2026-11/`) carries a
`release.json` without weight digests and would stop at O04 on the pod. It is superseded by
this image and must not be used for a rental.

Not done at the time of this file: push (see `PUSH.md` in this folder once it exists); any
GPU run; `init-campaign`, preflight or qualification on a pod.
