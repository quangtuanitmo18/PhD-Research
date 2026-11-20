# Push of the pass-2d image (2026-11-20) — evidence

Approved by the researcher in chat on 2026-11-20 after the build evidence (`41db1a2`) was checked
item by item; `docker login` and `docker logout` run by the researcher from the token file on this
machine; the token was never read or printed here.

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` **overwritten** |
| Local tag step | `docker tag paper1-nvidia-harness:0.1.0 tuanquang1811/paper1-nvidia-harness:0.1.0` (local; the tag's linux/amd64 id was `33814d21…`) |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` (`push.log`, rc 0) |
| Digest returned by the registry | `sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` |
| Acceptance | **equals the pass-2d manifest digest exactly**; `imagetools inspect --raw` by digest: `application/vnd.oci.image.manifest.v1+json` (an image manifest, not an index), config `sha256:f215673d…5a43` = `image.iid`, 48 layers (`imagetools-logged-in.txt`) |
| After `docker logout`, the same command | refused: `pull access denied … insufficient_scope: authorization failed` (`imagetools-logged-out.txt`, rc 1): the repository is not public; the machine is logged out |

Reference to pull on the pod:
`tuanquang1811/paper1-nvidia-harness@sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b`.

**Runpod template** `iqohd78gsq` updated (PATCH: `image` and `name` only): image = the reference above,
name `paper1-harness-2c` → `paper1-harness-2d`. Read back after the update: registry
`cmwo2l1xq000r9p2rpezodu4d`, container disk 80 GB, volume 200 GB at `/workspace`, port `22/tcp`,
`PUBLIC_KEY` from the secret, private, `startSsh` false — unchanged.

**Superseded:** `sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` (pass 2c),
and before it `9ed0453e…184c` (pass 2b) and `9189ced0…98fa` (pass 2). Every line that cites the 2c
digest in the rental documents (`docs/plans/2026-11-17-paper1-pilot-v4-stage-b-command-sheet-plan.md`,
`…-stage-c-command-sheet-plan.md`, `…-rental1-request.md`, `2026-11-18-…-rental1-operator-guide-plan.md`,
`2026-11-18-…-server-requirements-plan.md`) is marked SUPERSEDED 2026-11-20 with the 2d reference;
evidence bundles of earlier passes are history and are not edited. Tag `0.1.0` points to pass 2d;
earlier manifests may remain untagged; always pull by the digest above.

Registry commands run for this push, all approved: one push, two `imagetools inspect` by digest.
The two by-digest base pulls of the build are recorded in `digest-pulls.json`.

Not done: any pull of this image on a pod; rental.
