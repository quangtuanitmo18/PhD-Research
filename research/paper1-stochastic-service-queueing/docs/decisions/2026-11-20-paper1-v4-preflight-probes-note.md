# Paper 1 — campaign v4: two preflight probes that a Runpod A100 pod cannot pass

- **Date:** 2026-11-20
- **Status:** DRAFT — awaiting the researcher's sign-off. Nothing below is implemented.
- **Evidence:** `docs/evidence/stage-c-attempt2-2026-11/` (A100 pod in US-WA-1, preflight rc 2).
- **Scope:** preflight (O06) checks in `src/paper1/nvidia_qualification.py`. No estimator, split,
  threshold, workload, source digest or measurement path changes. A new image (pass 2d) and a new
  release descriptor follow from any code change.

## 1. What happened

On a real A100 pod, every step up to O05 passed; preflight refused with
`WORKSPACE_DISK_PROBE_FAILED`, `INSUFFICIENT_FREE_DISK`, `FOREIGN_LISTENER_DETECTED`. Two causes,
both checked on the pod:

- **A (defect).** `_verify_persistent_workspace_mount` (line 436) refuses a mounts file that is a
  symlink; on Linux `/proc/mounts` is always the symlink `self/mounts`. The free-disk probe therefore
  fails on every Linux host. The workspace mount itself is valid (fuse, own mount point, own device).
- **B (rule).** `check_runtime` (line 2309) refuses any listening port other than 22. A Runpod pod
  also listens on `127.0.0.11:<random port>`, owned by no process in the container: Docker's
  embedded DNS resolver. No decision record states the rule; it came with the first harness
  (`100433f`).

## 2. Part A — fix the mounts read (Category A, needs authorization only)

Single standard fix: read `/proc/self/mounts` (the target of the symlink) by default, and keep
refusing a symlinked file only when the caller passes an explicit `proc_mounts_path`. Tests: the
default path on a host where `/proc/mounts` is a symlink passes; a symlinked explicit path still
fails; an ephemeral `/workspace` (tmpfs, or the container root) still fails.

This changes no rule; it makes the existing rule run. It touches `src/paper1/` (guardrail 4), so
it needs the researcher's go-ahead in chat, not a signature.

## 3. Part B — the listener rule (Category B, needs signature)

The rule's purpose: no other service on the machine that could take CPU, memory, network or GPU
from the measured server, and nothing reachable from outside except SSH.

| Option | Change | Keeps the purpose? | Risk |
|---|---|---|---|
| **B1 (recommended)** | Exempt listeners bound to exactly `127.0.0.11` (any port). Everything else stays: any other port, or port on any other address, refuses. The probe records address and port, and the full list goes into the preflight evidence. | Yes: a resolver on loopback receives no outside traffic and does no GPU work; GPU processes are checked separately (`foreign_gpu_pids`). | Very small: something else would have to bind `127.0.0.11` on purpose. |
| B2 | Exempt every loopback listener (`127.0.0.0/8`, `::1`). | Partly: a foreign local service on loopback could still use CPU. | Larger than needed. |
| B3 | Keep the rule; run with host networking. | — | Not available on Runpod. |

Recommendation: **B1**. It is the narrowest change that lets a Runpod pod pass, and it keeps the
rule for every other listener. The same rule applies to every v4 campaign (pilot, DEV, FINAL), so
R4.12 is not affected.

## 4. What follows if signed

1. Implement Part A and B1 with tests on a branch from `feature/paper1-pilot-rental1`.
2. In the same pass 2d, if the researcher agrees separately: `prepare-assets` writes `REVISION`
   (removes the manual step B4b); thread caps and cgroup CPU accounting need their own note
   (values to be fixed in writing first).
3. Rebuild, tokenizer gate 71 656/71 656, full suite, new release descriptor, push request.
4. Before any A100: a cheap-pod run through **O06 with real probes**, reading each probe result
   (disk, listeners, CPU, RAM), not only the exit code.

## 5. Sign-off

- [ ] Part A authorized (researcher, in chat) — date:
- [ ] Part B option chosen: B1 / B2 / other — signed by: Tran Quang Tuan (quangtuanitmo18) — date:
