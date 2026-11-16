# Pass-2 image build (2026-11-16) — evidence

Built on the researcher's Mac (Docker Desktop, linux/amd64 under emulation), approved in chat
on 2026-11-16. **Not pushed.** No GPU, no rental. Sources at `4f6bfad`
(`feature/paper1-v4-model-layer`). Files here are copies of the build outputs under
`~/paper1-builds/pass2-2026-11-16/out-build2/`; the OCI archive (8.9 GB) stays there.

| Item | Value |
|---|---|
| Image, manifest digest (linux/amd64) | `sha256:9189ced06c806e9949cb8f400f6fedff79487b50066828bc38a306b040ef98fa` |
| Image, config digest (`image.iid`) | `sha256:c762def4d94db2732468cd3c0517710b8fc4e01199e01c6777ffdea12b2ba256` |
| OCI archive `.tar.zst`, SHA-256 | `77c0c893cf0f4a158bf6aff53c9ce6777d944233444f7cf1f71603da9152b6b8` |
| Base image, pulled by digest | `vllm/vllm-openai@sha256:e1c1ff1a…3f97` at 2026-11-16T19:50:47Z |
| uv image, pulled by digest | `ghcr.io/astral-sh/uv@sha256:031ddbc7…8e2d` at 2026-11-16T19:50:53Z |
| Release descriptor SHA-256 | `075ba152c5aefc5be36b2b4e5de28aa0b3c3f305e25358257e50bb9cb65b5e42` (92 tracked files) |
| Shipped tree manifest SHA-256 | `52741e4b539b639a318e2cca1659601fd42479045981678934ef11e6ef6fdb33` (2.2.0, label-free) |
| R24 | the loaded image, inspected by the id of `image-loaded.iid`, is `sha256:9189ced0…98fa` = the exported manifest digest |
| Tokenizer gate R0–R4, in this image, `--network none` | `PASS`: 71 656 of 71 656 prompts with the same count; no pending drop; R1 probe passed (29 and 39 tokens; chat-template and tokenizer-file digests as pinned); transformers 5.13.0, tokenizers 0.22.2 |
| Prompt counts from the bank | slice prompts 70 074 + exact-fit prompts 1 582 = 71 656 |
| Gate manifest | SHA-256 `892685ad…fb7eb`; `image_id` = the config digest above (a valid digest) |
| `verify_release_and_receipt` | `release_ready` true, `v3_release_ready` true, both by-digest pulls recorded, no pending gate, no error |

Same result as the pre-check in the pass-1 image (71 656 of 71 656), as required.

The first attempt of pass 2 (sources at `af4d2d0`) stopped after 36 s at the last Dockerfile
step: the installed harness package could not be imported
(`paper1.nvidia_release` read the vLLM source manifest at import from a path that exists only
in the repository layout). Fixed in `4f6bfad`; the image now runs the preflight check of the
installed vLLM source itself at build time, and that step passed.

One command outside the approved set was run while diagnosing a `docker image inspect`
problem: `docker buildx imagetools inspect paper1-nvidia-harness:0.1.0`, which asked Docker Hub
for that name and was refused. Nothing but the image name left the machine. Rule since then:
no command talks to a registry except the two by-digest pulls and an approved push.

Not done: push; any GPU run; `init-campaign`, preflight or qualification on a pod.
