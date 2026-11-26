# Push of the pass-2h image (2026-11-23): evidence

Approved by the researcher in chat on 2026-11-23 ("2h accepted. Push approved, same procedure"),
after he checked the build evidence (`bb03e44`), the T8 gate on `6ad1408` and that `src`/`environment`
did not change between `6ad1408` and the build commit `5878ec7`.

- He ran `docker login` and `docker logout` himself, from the token file on this machine; the token
  was never read or printed here. Login succeeded on the first try.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` **overwritten** (was 2g) |
| Local tag step | `docker tag paper1-nvidia-harness:0.1.0 tuanquang1811/paper1-nvidia-harness:0.1.0`. Local id `6d379de8…` (a manifest list: the amd64 manifest plus buildx's attestation manifest) |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` (`push.log.gz`, verbatim, rc 0) |
| Digest returned by the registry | `sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` |
| Acceptance | **equals the pass-2h manifest digest exactly** (receipt `built_image_digest`) |
| `imagetools inspect --raw` by digest, logged in | `imagetools-logged-in.txt`, rc 0: `application/vnd.oci.image.manifest.v1+json`, an image manifest and not an index; config `sha256:9a76ad77…eedc` = `image.iid`; 48 layers |
| The same command after `docker logout` | refused: `pull access denied … insufficient_scope: authorization failed` (`imagetools-logged-out.txt`, rc 1). The repository is not public |

**Push attempt 1 failed** (`push-attempt1-failed.log.gz`, rc 1): after several layers were pushed, a
blob upload ended with `use of closed network connection` on Docker Desktop's proxy connection
(`192.168.65.1:3128`). A network error, not a code or registry refusal. The researcher said "Try
again"; attempt 2 ran the same command on the same local image and succeeded (already-pushed layers
were skipped by the registry).

Reference to pull on the pod:
`tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67`.

**Runpod template `iqohd78gsq`** was updated by a PATCH of `image` and `name` only:
- image = the reference above;
- name `paper1-harness-2g` → `paper1-harness-2h`.

Read back after the update, everything else unchanged: registry `cmwo2l1xq000r9p2rpezodu4d`,
container disk 80 GB, volume 200 GB at `/workspace`, port `22/tcp`, `PUBLIC_KEY` from the secret,
private. This is the only template, so the A100 and the CPU pod both use the 2h digest.

**Superseded:** `sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (pass 2g).
- Every line citing it as the current image in the rental documents now carries "pass 2g SUPERSEDED
  2026-11-23" with the 2h reference: rental request, stage-B and stage-C sheets, server
  requirements, operator guide (two places) and the CPU-pod sheet (line 123).
- The guide's C0 (release `f054e2a9…`, also in C8R7 and C12), C1 (template `paper1-harness-2h`) and
  B6 (receipt path `docs/evidence/pass2h-build-2026-11/release-build-receipt.json`) are filled. The
  2g block is struck through.
- Section 10 of the CPU-pod sheet records how the 2026-11-23 T9 on 2g was done; it is history and
  keeps the 2g names. The next run, on 2h, is section 12.
- Evidence bundles of earlier passes are history and were not edited.

Registry commands run for this push, all approved: two push attempts (one lost to the network) and
two `imagetools inspect` by digest (one logged in, one after logout).

**Local disk after the push** (approved in chat): the uncompressed `.tar` of 2h was deleted; the
`.tar.zst` with its `.sha256` stays beside it.

Not done: any pull of this image on a pod; any rental. **No A100 rental until T9 is green.**
