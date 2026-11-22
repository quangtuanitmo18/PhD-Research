# Push of the pass-2e image (2026-11-22) — evidence

Approved by the researcher in chat on 2026-11-22, after he checked the build evidence (`2d17936`).
He ran `docker login` and `docker logout` himself from the token file on this machine; the token was
never read or printed here.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` **overwritten** |
| Local tag step | `docker tag paper1-nvidia-harness:0.1.0 tuanquang1811/paper1-nvidia-harness:0.1.0`. The local id is `d6f8b142…` (a manifest list holding the amd64 manifest plus buildx's attestation manifest); in pass 2d the local id was the manifest itself |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` (`push.log.gz`, verbatim, rc 0, 17 s: most layers were already in the repository from pass 2d) |
| Digest returned by the registry | `sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` |
| Acceptance | **equals the pass-2e manifest digest exactly** (receipt `built_image_digest`). `imagetools inspect --raw` by digest, logged in (`imagetools-logged-in.txt`, rc 0): `application/vnd.oci.image.manifest.v1+json`, an image manifest and not an index; config `sha256:2941f3f5…ee50` = `image.iid`; 48 layers |
| After `docker logout`, the same command | refused: `pull access denied … insufficient_scope: authorization failed` (`imagetools-logged-out.txt`, rc 1). The repository is not public |

Reference to pull on the pod:
`tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19`.

**Runpod template** `iqohd78gsq` updated (PATCH of `image` and `name` only): image = the reference
above, name `paper1-harness-2d` → `paper1-harness-2e`. Read back after the update, unchanged: registry
`cmwo2l1xq000r9p2rpezodu4d`, container disk 80 GB, volume 200 GB at `/workspace`, port `22/tcp`,
`PUBLIC_KEY` from the secret, private.

**Superseded:** `sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` (pass 2d),
and the earlier 2c, 2b and 2 manifests. Every line citing the 2d digest in the rental documents
(rental request, stage-B and stage-C sheets, server requirements, operator guide) now carries
"pass 2d SUPERSEDED 2026-11-22" with the 2e reference. The guide's C0 (release `dd44037e…`), C1
(template `paper1-harness-2e`) and B6 (receipt path) are filled. Evidence bundles of earlier passes
are history and were not edited.

Registry commands run for this push, all approved: one push and two `imagetools inspect` by digest.

**Moved to T9 (the CPU pod), by decision of 2026-11-22:**
- the Docker preflight on the Mac;
- `init-campaign` v4 inside the image with D5 on the real vLLM.

On the CPU pod, preflight runs for real with only `nvidia-smi` and `vllm_cli_flags` faked, and T3 runs
`init-campaign` with D5 on the real patched vLLM (difference set exactly
`{scheduler.py, request.py}`). The T9 evidence must show both explicitly.
**No A100 rental until T9 is green.**

Not done: any pull of this image on a pod; any rental.
