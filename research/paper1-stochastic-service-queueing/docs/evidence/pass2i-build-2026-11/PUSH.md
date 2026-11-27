# Push of image 2i (2026-11-27): evidence

**Approval.** The researcher approved the push in chat on 2026-11-27 ("Duyệt push 2i"). This followed the reviewer's review of image 2i, item P3.

**Login.** The researcher ran `docker login` and `docker logout` himself, from the token file on this machine. The token was never read or printed here. Login succeeded on the first try.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` **overwritten**; it pointed to 2h before |
| Local tag step | `docker tag sha256:cdf4cea5…e52b tuanquang1811/paper1-nvidia-harness:0.1.0`. The tag was applied to the local image id, a manifest list holding the amd64 manifest and the attestation |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0`, rc 0, first attempt. Full output, unedited: `push.log.gz` |
| Digest returned by the registry | `sha256:2aa33e4ddce48d0eb79dd33295d888685d37aefec8bb99b04d1cbd4feffabe7d` |
| Acceptance | **Equals the 2i manifest digest exactly**: receipt `built_image_digest` and `image-loaded.inspect-id` |
| `imagetools inspect --raw` by digest, logged in | rc 0 (`imagetools-logged-in.txt`). Media type `application/vnd.oci.image.manifest.v1+json`: an image manifest, not an index. Config `sha256:daead109…94bf` equals `image.iid`. 48 layers |
| The same command after `docker logout` | Refused, rc 1 (`imagetools-logged-out.txt`): `pull access denied … insufficient_scope: authorization failed`. The repository is not public |

**Reference to pull on a pod:** `tuanquang1811/paper1-nvidia-harness@sha256:2aa33e4ddce48d0eb79dd33295d888685d37aefec8bb99b04d1cbd4feffabe7d`.

## Runpod template

- **A new template** `paper1-harness-2i` was created, id **`ek99e8rcua`**, as the review asked. Earlier passes renamed the one template instead.
- Image: the reference above, by digest.
- Every other field was copied from `iqohd78gsq` as read back before the create:
  - registry credential `cmwo2l1xq000r9p2rpezodu4d`;
  - container disk 80 GB;
  - persistent volume 200 GB at `/workspace`;
  - port `22/tcp`;
  - `PUBLIC_KEY` from the secret;
  - private; start command empty; `startSsh` and `startJupyter` false.
- `iqohd78gsq` (`paper1-harness-2h`, image `66d430de…`) is unchanged and kept for reference.

## Operator guide

The guide is `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`. The following now name 2i:
- the current-values table: image, release `83dd821e…` with 98 files, and template `ek99e8rcua`;
- A4 and B6 (the receipt path);
- C0 (expected release and file count);
- C1 (`templateId`);
- C8R7 (`C0_RELEASE` and the `verified_file_count` grep, now 98);
- the build notes;
- the image history appendix, where 2h is replaced on 2026-11-27.

The four `cd` lines into the pilot worktree (`paper1-v14-b3`, release `f054e2a9…`) now point to `paper1-v4-run-limits`. That branch holds release `83dd821e`, and the Mac-side checks must run on the release in the image. Without this change, C0 and C8R7 would stop falsely on the old pin, as O1 did after T9 on 2h. The sign-helper SHA (C4, `ab8eeefa…`) is unchanged.

## Registry and disk

**Registry commands for this push**, all approved:
- one push;
- two `imagetools inspect` by digest: one logged in, one after logout.

**Local disk:** the uncompressed `.tar` of 2i (8.57 GiB) is still in `~/paper1-builds/pass2i-2026-11-27/out-build/`. Deleting it waits for the researcher's word.

## Not done

- Any pull of this image on a pod.
- Any rental.
- T9 needs its own approval (CPU-pod sheet, section 13).
- **No A100 pod before T9 is green and the pilot-2 run table is reviewed.**
