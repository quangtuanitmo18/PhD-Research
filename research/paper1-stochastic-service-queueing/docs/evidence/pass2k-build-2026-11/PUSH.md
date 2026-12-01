# Push of image 2k (2026-12-01): evidence

**Approval.** The researcher approved it in chat on 2026-12-01 with "Duyệt cả hai" (the push and T9). This followed the reviewer's acceptance of the dry-run (2026-11-30).

**Login.** The researcher ran `docker login` and `docker logout` himself, from the token file. The token was never read here.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private). Tag `0.1.0` **overwritten**: it pointed to 2j before |
| Local tag | `docker tag sha256:303d9905…ee96 tuanquang1811/paper1-nvidia-harness:0.1.0` |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0`. rc 0, first attempt (`push.log.gz`) |
| Digest returned by the registry | `sha256:ff1e9ef0ec5bdddd726957a0c7e78f88d0db2cd20f98e097446822c155449528` |
| Acceptance | **Equals the 2k manifest digest exactly** (receipt `built_image_digest` and `image-loaded.inspect-id`) |
| `imagetools inspect --raw` by digest, logged in | rc 0. An image manifest (`application/vnd.oci.image.manifest.v1+json`), with config `sha256:87464d0c…` = `image.iid`, and 48 layers |
| The same after `docker logout` | Refused, rc 1: `insufficient_scope: authorization failed`. The repository is not public |

**Pull reference:** `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0ec5bdddd726957a0c7e78f88d0db2cd20f98e097446822c155449528`.

**Runpod template:**
- New template **`w2dkxotzfs`**, `paper1-harness-2k`, with the image by digest.
- Every other field is as `sy54lcl3fo` (2j), read back after the create: registry credential `cmwo2l1xq000r9p2rpezodu4d`, 80 GB disk, 200 GB at `/workspace`, `22/tcp`, `PUBLIC_KEY` from the secret, private.
- `sy54lcl3fo` (2j) is unchanged.

**Operator guide and sheet §16:** the template id is filled in.

**Next:** T9 on a CPU pod (sheet §16, M1–M8).
