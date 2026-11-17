# Push of the pass-2 image (2026-11-17) — evidence

Approved by the researcher in chat (repository created Private by the researcher; `docker
login` with a read-write token done by the researcher; the token was never read or printed
here).

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` (18 s; the base-image layers were mounted from `vllm/vllm-openai`, not uploaded) |
| Digest returned by the registry | `sha256:9189ced06c806e9949cb8f400f6fedff79487b50066828bc38a306b040ef98fa` |
| Acceptance | **equals the pass-2 manifest digest exactly**; it is the image manifest itself (`application/vnd.oci.image.manifest.v1+json`), not an index, so there is one digest, not two |
| `imagetools inspect` by digest, logged in | succeeds (`imagetools-logged-in.txt`) |
| `docker logout`, then the same command | refused: `pull access denied … insufficient_scope: authorization failed` (`imagetools-logged-out.txt`): the repository is not public |

Reference to pull on the pod:
`tuanquang1811/paper1-nvidia-harness@sha256:9189ced06c806e9949cb8f400f6fedff79487b50066828bc38a306b040ef98fa`.

Registry commands run for the push, all approved: one push, two `imagetools inspect` by
digest. The machine is logged out of Docker Hub since then.

Not done: any pull of this image on a GPU host; rental.

## Superseded (added 2026-11-17)

This image (`sha256:9189ced0…98fa`) is superseded by the pass-2b image
`sha256:9ed0453e6cb1d6724255fb552609dd252a9393f9bb0ca3b69ad871fe2b7c184c`
(`docs/evidence/pass2b-build-2026-11/PUSH.md`): its `release.json` has no pinned weight
digests. Tag `0.1.0` was overwritten on 2026-11-17 and no longer points to it. Do not use it.
