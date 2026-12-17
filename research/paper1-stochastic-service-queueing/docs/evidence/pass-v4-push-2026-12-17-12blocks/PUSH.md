# Push of the 12-block v4 image (2026-12-17): evidence

**Approval.** In chat, 2026-12-17: "Đã login, push đi" (after the question naming image `084c5cc5…`, repo
`tuanquang1811/paper1-nvidia-harness`, tag `0.1.0`). Preconditions: the 12-block addendum signed in the researcher's own
words (records `586487b`); G1 PASS on `dd90185`; container run to S5r PASS (`docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/`).

**Login.** The researcher ran `docker login` himself, from the token file. The token was never read here.

| Item | Value |
|---|---|
| Release | descriptor `67d562f38d79c01080ddaba14663bdf6e9cbe28ae8456b9e147462b5afb7c739`, cut `dd90185` |
| Build receipt | G1 worktree `dist/nvidia-release/release-build-receipt.json` (copied into the container bundle by `570e1fb`): built_image_digest = oci_manifest_digest = `sha256:084c5cc5…4c01` |
| Local tag | `docker tag sha256:f3d26c9e3171a7c0e01752b50516ae847b88e20c9fae0920a508ec0fa5735904 tuanquang1811/paper1-nvidia-harness:0.1.0` (`image-loaded.iid`) |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0`, 12:48:13Z–12:48:43Z UTC, rc 0 (`push.log.gz`) |
| Tag `0.1.0` | **overwritten**: it pointed to `8cfe7a89…` (2026-12-16). That image stays pullable by digest |
| Digest returned by the registry | `sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01` — **equal to the build's manifest digest** |
| `docker buildx imagetools inspect --raw` by digest | rc 0; OCI image manifest, config `sha256:fb6a1a2e…` (= `image.iid`), 48 layers; SHA-256 of the saved bytes = `084c5cc5…` (`imagetools-inspect-raw.json`) |
| Runpod template | **`mtqg07i5m1`** `paper1-harness-v4-12blk`, image by digest `…@sha256:084c5cc5…`, other fields as `uqi81i3e8t` (disk 80 GB, persistent /workspace 200 GB, 22/tcp, private registry credential `cmwo2l1xq000r9p2rpezodu4d`, startSsh/startJupyter false); read back equal. Creating a template costs nothing. `uqi81i3e8t` (old image) is kept, not used |

**Pull reference:** `tuanquang1811/paper1-nvidia-harness@sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01`.

Not done: no pod; T9 waits for the researcher's "go" with price and balance (sheet: expected 9.31 h, hard cap 14 h).
