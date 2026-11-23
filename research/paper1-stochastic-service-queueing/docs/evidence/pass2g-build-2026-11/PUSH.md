# Push of the pass-2g image (2026-11-23): evidence

Approved by the researcher in chat on 2026-11-23, after he checked the build evidence (`c6a9a28`)
and the W-e implementation.

- He ran `docker login` and `docker logout` himself, from the token file on this machine; the token
  was never read or printed here. Login succeeded on the first try.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` **overwritten** (was 2f) |
| Local tag step | `docker tag paper1-nvidia-harness:0.1.0 tuanquang1811/paper1-nvidia-harness:0.1.0`. Local id `b8999d47…` (a manifest list: the amd64 manifest plus buildx's attestation manifest) |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` (`push.log.gz`, verbatim, rc 0) |
| Digest returned by the registry | `sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` |
| Acceptance | **equals the pass-2g manifest digest exactly** (receipt `built_image_digest`) |
| `imagetools inspect --raw` by digest, logged in | `imagetools-logged-in.txt`, rc 0: `application/vnd.oci.image.manifest.v1+json`, an image manifest and not an index; config `sha256:7cc1f905…f140` = `image.iid`; 48 layers |
| The same command after `docker logout` | refused: `pull access denied … insufficient_scope: authorization failed` (`imagetools-logged-out.txt`, rc 1). The repository is not public |

The first logged-out attempt ended in a **TLS handshake timeout** to `auth.docker.io`
(`imagetools-logged-out-attempt1-tls-timeout.txt`). That is a network error, not a refusal, so it
does not count as evidence. The next attempt got the refusal above.

Reference to pull on the pod:
`tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85`.

**Runpod template `iqohd78gsq`** was updated by a PATCH of `image` and `name` only:
- image = the reference above;
- name `paper1-harness-2f` → `paper1-harness-2g`.

Read back after the update, everything else unchanged: registry `cmwo2l1xq000r9p2rpezodu4d`,
container disk 80 GB, volume 200 GB at `/workspace`, port `22/tcp`, `PUBLIC_KEY` from the secret,
private. This is the only template, so the A100 and the CPU pod both use the 2g digest.

**Superseded:** `sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (pass 2f).
- Every line citing it as the current image in the rental documents now carries "pass 2f SUPERSEDED
  2026-11-23" with the 2g reference: rental request, stage-B and stage-C sheets, server
  requirements, operator guide (two places) and the CPU-pod sheet.
- The guide's C0 (release `8ab788a6…`), C1 (template `paper1-harness-2g`) and B6 (receipt path
  `docs/evidence/pass2g-build-2026-11/release-build-receipt.json`) are filled. The 2f block is
  struck through.
- Section 8 of the CPU-pod sheet records how the 2026-11-23 run on 2f was done; it is history and
  keeps the 2f names. Section 10 is the next run, on 2g.
- Evidence bundles of earlier passes are history and were not edited.

Registry commands run for this push, all approved: one push and three `imagetools inspect` by
digest (one logged in; two after logout, the first lost to the timeout).

**Local disk after the push** (approved in chat): the uncompressed `.tar` of 2g and of 2e were
deleted; the `.tar.zst` with its `.sha256` stays beside each. Only `assets-8ab788a6` remains.

Not done: any pull of this image on a pod; any rental. **No A100 rental until T9 is green.**
