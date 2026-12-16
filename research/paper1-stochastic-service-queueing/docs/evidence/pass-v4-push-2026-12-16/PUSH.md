# Push of the v4 main-rental image (2026-12-16): evidence

**Approval.** The researcher approved the push in chat on 2026-12-16. He relayed the reviewer's round-25 ruling B: "nhà nghiên cứu duyệt push 8cfe7a89 lên repo private tuanquang1811/paper1-nvidia-harness, tag 0.1.0".

**Login.** The researcher ran `docker login` himself, from the token file. The token was never read here.

| Item | Value |
|---|---|
| Release | descriptor `b248208d21737a5ddfd69bf967bc3b3f9181551feec4647cb7596cbe546ab276`, cut `833f431` (G1 PASS, batch plan round 23) |
| Build receipt | `dist/nvidia-release/release-build-receipt.json` of the G1 worktree (copied into the bundle by `3ced703`): `built_image_digest` = `oci_manifest_digest` = `sha256:8cfe7a89…`, `built_image_id` `sha256:ed906b2b…` |
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private). Tag `0.1.0` **overwritten**: it pointed to 2k (`ff1e9ef0…`) before. 2k stays pullable by its digest |
| Local tag | `docker tag sha256:273f5359e6bbd365518459e0eaa4ed4131a1738c58a0134ed4cf772048ce3621 tuanquang1811/paper1-nvidia-harness:0.1.0`. `273f5359…` is the id of the loaded image (`image-loaded.iid`) |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0`, 12:14:08Z–12:14:41Z UTC. rc 0 on the first attempt (`push.log.gz`) |
| Digest returned by the registry | `sha256:8cfe7a89b2a7307590e4ddb4be8ed771ec9e6fbd11d78c08ee74faa6b7745c7f` |
| Acceptance | **Equal to the build's manifest digest** (receipt and `image-loaded.inspect-id`) |
| `docker buildx imagetools inspect --raw` by digest, logged in | rc 0. An image manifest (`application/vnd.oci.image.manifest.v1+json`) with config `sha256:ed906b2b…` (= `image.iid`) and 48 layers. The saved raw bytes (`imagetools-inspect-raw.json`) hash to `8cfe7a89…` |

**Pull reference:** `tuanquang1811/paper1-nvidia-harness@sha256:8cfe7a89b2a7307590e4ddb4be8ed771ec9e6fbd11d78c08ee74faa6b7745c7f`.

**Not done here:**
- No `docker logout` check of privacy. The repository is the same private repository as for 2k, whose push record shows a logged-out pull being refused.
- No Runpod template yet. Template `w2dkxotzfs` (`paper1-harness-2k`, read 2026-12-16) names the 2k image by digest (`…@sha256:ff1e9ef0…`), so it does **not** run this image. T9 needs a new template by this digest (`paper1-harness-v4`), with every other field as `w2dkxotzfs`.
