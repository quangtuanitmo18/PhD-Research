# Push of the pass-2b image (2026-11-17) — evidence

Approved by the researcher in chat on 2026-11-17 (repository Private; `docker login` run by
the researcher from the token file on this machine; the token was never read or printed
here).

| Item | Value |
|---|---|
| Repository | `tuanquang1811/paper1-nvidia-harness` (Docker Hub, private), tag `0.1.0` **overwritten** |
| Command | `docker push --platform linux/amd64 tuanquang1811/paper1-nvidia-harness:0.1.0` (`push.log`) |
| Digest returned by the registry | `sha256:9ed0453e6cb1d6724255fb552609dd252a9393f9bb0ca3b69ad871fe2b7c184c` |
| Acceptance | **equals the pass-2b manifest digest exactly**; an image manifest (`application/vnd.oci.image.manifest.v1+json`), not an index |
| `imagetools inspect` by digest, logged in | succeeds (`imagetools-logged-in.txt`) |
| `docker logout`, then the same command | refused: `pull access denied … insufficient_scope: authorization failed` (`imagetools-logged-out.txt`): the repository is not public |

Reference to pull on the pod:
`tuanquang1811/paper1-nvidia-harness@sha256:9ed0453e6cb1d6724255fb552609dd252a9393f9bb0ca3b69ad871fe2b7c184c`.

**Superseded:** `sha256:9189ced06c806e9949cb8f400f6fedff79487b50066828bc38a306b040ef98fa`
(pass 2, pushed earlier on 2026-11-17). Tag `0.1.0` no longer points to it; it has no pinned
weight digests and must not be used. It may remain in the repository as an untagged
manifest; always pull by the digest above.

Registry commands run for this push, all approved: one push, two `imagetools inspect` by
digest. The machine is logged out of Docker Hub since then.

Not done: any pull of this image on a pod; rental.

## Superseded (added 2026-11-17)

This image (`sha256:9ed0453e…184c`) is superseded by the pass-2c image
`sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f`
(`docs/evidence/pass2c-build-2026-11/PUSH.md`): it has no Python with both `pyarrow` and
`transformers`, so v4 `init-campaign` and `freeze` cannot run in it. Tag `0.1.0` was
overwritten on 2026-11-17. Do not use it.
