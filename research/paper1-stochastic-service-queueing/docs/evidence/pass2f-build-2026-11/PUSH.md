# Push of the pass-2f image (2026-11-22): evidence

Approved by the researcher in chat on 2026-11-22, after he checked the build evidence (`5fe8688`).

- He ran `docker login` and `docker logout` himself, from the token file on this machine; the token
  was never read or printed here.
- The first two `docker login` attempts failed with `EOF`, in Docker Desktop's internal proxy
  `http.docker.internal:3128`. From inside the Docker VM the registry answered normally (401 on
  `/v2/`, 200 from `auth.docker.io`). The third attempt succeeded. Whether Docker Desktop was restarted in between, as suggested, is not recorded.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` **overwritten** |
| Local tag step | `docker tag paper1-nvidia-harness:0.1.0 tuanquang1811/paper1-nvidia-harness:0.1.0`. Local id `d9f048e4…` (a manifest list: the amd64 manifest plus buildx's attestation manifest) |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` (`push.log.gz`, verbatim, rc 0) |
| Digest returned by the registry | `sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` |
| Acceptance | **equals the pass-2f manifest digest exactly** (receipt `built_image_digest`) |
| `imagetools inspect --raw` by digest, logged in | `imagetools-logged-in.txt`, rc 0: `application/vnd.oci.image.manifest.v1+json`, an image manifest and not an index; config `sha256:c6097fdb…49b3` = `image.iid`; 48 layers |
| The same command after `docker logout` | refused: `pull access denied … insufficient_scope: authorization failed` (`imagetools-logged-out.txt`, rc 1). The repository is not public |

Reference to pull on the pod:
`tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60`.

**Runpod template `iqohd78gsq`** was updated by a PATCH of `image` and `name` only:
- image = the reference above;
- name `paper1-harness-2e` → `paper1-harness-2f`.

Read back after the update, everything else unchanged: registry `cmwo2l1xq000r9p2rpezodu4d`,
container disk 80 GB, volume 200 GB at `/workspace`, port `22/tcp`, `PUBLIC_KEY` from the secret,
private.

This is the only template. The CPU pod of T9 is created from it with a CPU spec and a network volume
passed at create time, so the A100 and the CPU pod both use the 2f digest.

**Superseded:** `sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` (pass 2e).
- Every line citing it in the rental documents now carries "pass 2e SUPERSEDED 2026-11-22" with the 2f
  reference: rental request, stage-B and stage-C sheets, server requirements, operator guide and the
  CPU-pod sheet.
- The guide's C0 (release `93aa54ac…`), C1 (template `paper1-harness-2f`) and B6 (receipt path
  `docs/evidence/pass2f-build-2026-11/release-build-receipt.json`) are filled.
- Evidence bundles of earlier passes are history and were not edited.

Registry commands run for this push, all approved: one push and two `imagetools inspect` by digest.

Not done: any pull of this image on a pod; any rental. **No A100 rental until the T9 rerun is green.**
