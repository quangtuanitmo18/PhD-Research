# Push of image 2j (2026-11-27): evidence

**Approval.** The researcher approved it in chat on 2026-11-27 ("oke chốt cả 2 … duyệt cả 2": the push and T9). This followed the reviewer's A1–A5 ruling ("Proceed").

**Login.** The researcher ran `docker login` and `docker logout` himself, from the token file. The token was never read here.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private). Tag `0.1.0` **overwritten**; it pointed to 2i before |
| Local tag | `docker tag sha256:ac6dee7a…cb9cb tuanquang1811/paper1-nvidia-harness:0.1.0` |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0`. rc 0, first attempt (`push.log.gz`) |
| Digest returned by the registry | `sha256:4def3ac2ca776d6678c7a24f4d39e9062c9ee27e23e7421faf1ea02d8c9a53ad` |
| Acceptance | **Equals the 2j manifest digest exactly**: receipt `built_image_digest` and `image-loaded.inspect-id` |
| `imagetools inspect --raw` by digest, logged in | rc 0. An image manifest (`application/vnd.oci.image.manifest.v1+json`), with config `sha256:60781f56…c610a7` = `image.iid`, and 48 layers |
| The same after `docker logout` | Refused, rc 1: `insufficient_scope: authorization failed`. The repository is not public |

**Pull reference:** `tuanquang1811/paper1-nvidia-harness@sha256:4def3ac2ca776d6678c7a24f4d39e9062c9ee27e23e7421faf1ea02d8c9a53ad`.

**Runpod template:**
- New template **`sy54lcl3fo`**, `paper1-harness-2j`, with the image by digest.
- Every other field is as `ek99e8rcua` (2i): registry credential `cmwo2l1xq000r9p2rpezodu4d`, 80 GB disk, 200 GB at `/workspace`, `22/tcp`, `PUBLIC_KEY` from the secret, private.
- `ek99e8rcua` (2i) and `iqohd78gsq` (2h) are unchanged.

**Operator guide.** These now name 2j:
- the current-values table: image, release `044b1fd7…` (98 files), template `sy54lcl3fo`;
- A4, B6 (receipt), C0, C1, C8R7;
- the build notes and the image history appendix (2i replaced 2026-11-27).

**Registry commands.** One push, and two `imagetools inspect` by digest.

**Next:** T9 on a CPU pod (sheet §14, T1–T6).
