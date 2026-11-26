# Stage C attempt 2 (2026-11-20) — stopped at O06 preflight

Pod `ujvasde56scqrv` "paper1-pilot-rental1", created by Claude Code through the Runpod MCP after
the researcher's "tạo" in chat: Secure Cloud, on-demand, 1 × NVIDIA A100-SXM4-80GB, template
`iqohd78gsq` (image `tuanquang1811/paper1-nvidia-harness@sha256:ef3fcd7f…2d9f`, pass 2c),
`gpu.minVcpuCountPerGpu` 20, placed in US-WA-1 (`gpu.vcpuCount` 32), 80 GB container disk,
200 GB volume disk at `/workspace`. Created 07:41:18Z, image ready about 07:45Z, deleted by
Claude Code at the researcher's "Xóa pod ngay" (HTTP 204, `list-pods` read back empty) about
08:02Z: about 21 minutes, about 0.8 USD. Commands ran through the MCP `exec-pod` tool (no SSH).
No qualify, estimate, freeze or collect ran; nothing was signed; no measurement exists.

Logs and the scripts used are in `pod-logs/` (copied from the pod before deletion).

## Results

| Step | Result | File |
|---|---|---|
| C0 (Mac) | HEAD `d2711b4`; release `a05eadc3…d4d6`; build receipt `dcea23a2…d332`; sign helpers `fa7f1a60…f248` | — |
| C3 | `NVIDIA A100-SXM4-80GB, 595.112.07, 81920 MiB`; `_probe_linux_vcpu()` **27** (cgroup v1 quota 2720000/100000); RAM 232.83 GB; `/workspace` fuse `mfs#us-wa-1.runpod.net`, 177 TB free; persistence mode, ECC on, MIG off, power limit 400 W | — |
| B1 | as expected | `b1.txt` |
| O03 | `descriptor_verified` true, 92 files, no errors | `o03.json` |
| B4 | both models downloaded, rc 0, about 25 s, 20 GB | `b4-*.log`, `b4-*.rc` |
| B4b | `REVISION` written; `0ea063dd…7a76` (7B), `702c40b8…dec7` (3B) = pinned | `b4b-revision.sha256` |
| O04 (B5) | rc 0, `FULL_WEIGHTS_READY`, `verified` true, no errors, 2 min 35 s | `b5.json` |
| Receipt and helpers to pod | sent by base64 through `exec-pod`; SHA-256 on the pod equal to the repo files | — |
| O05 (B7) | `release_ready` true, `v3_release_ready` true, no errors, no pending gates, `IMAGE_BUILT` | `o05.json` |
| C5 init-campaign | rc 0 | `c5-init.json` |
| **C5 preflight** | **rc 2, no output, no `preflight.json`** | `c5-preflight*.rc` |

The first two preflight runs were started with plain `nohup` inside an `exec-pod` call; the second
of them died with the call and left nothing. The third ran under `setsid` and finished on its own
with rc 2 after 38 s. `preflight` prints nothing when it refuses (`_run_preflight_cmd`,
`src/paper1/nvidia_commands.py:2966`, returns 2 on every failure path).

## Diagnosis (read-only replay, `c5-diag.py`, output `c5-diag.out`)

The replay ran the same steps as `_run_preflight_cmd` without writing anything. Steps 1–5
passed (release digests, runtime config, no forbidden overrides, execution assets ready, no model
base URL configured). `check_runtime` returned `preflight_ok` false with:

```
errors ["WORKSPACE_DISK_PROBE_FAILED", "INSUFFICIENT_FREE_DISK", "FOREIGN_LISTENER_DETECTED"]
```

1. **Disk probe — a code defect.** `_verify_persistent_workspace_mount`
   (`src/paper1/nvidia_qualification.py:436`) returns False when the mounts file is a symlink.
   On Linux `/proc/mounts` is always the symlink `self/mounts` (seen on the pod:
   `lrwxrwxrwx … /proc/mounts -> self/mounts`). So `_probe_free_disk_gb` returns
   `ERROR:WORKSPACE_DISK_PROBE_FAILED` on any Linux host, and the free-disk value is then not finite
   (`INSUFFICIENT_FREE_DISK`). The workspace itself is fine: its own mount (`/workspace`, fstype
   `fuse`, not in `_EPHEMERAL_ROOT_FSTYPES`), `os.path.ismount` true, a device different from `/`.
   The tests always pass an explicit regular-file `proc_mounts_path`, so the default path was never
   exercised; stage B stopped at O05/B8 and never ran preflight.
2. **Listener rule — a rule that a Runpod pod cannot meet.** `check_runtime` adds
   `FOREIGN_LISTENER_DETECTED` for any listening port other than 22 (line 2309). The pod listens on
   22 (sshd) and on `127.0.0.11:38571`, which belongs to no process in the container (`ss -lntp`
   shows no owner; the PID list has only docker-init, sshd and the exec shell). `127.0.0.11` is the
   address of Docker's embedded DNS resolver, which is present in containers on a user-defined
   Docker network. The rule came in with the first NVIDIA harness (`100433f`, 2026-10-31); no
   decision record states it.

Neither can be changed on the pod: the code is part of the pinned release, and editing it there
would break the release digests. A change needs code (guardrail 4) and, for item 2, a signed note
(`docs/decisions/2026-11-20-paper1-v4-preflight-probes-note.md`, draft), then a new image.

## Process gap

In the pass-2c exercise (`docs/evidence/pass2c-build-2026-11/in-image/exercise.sh`, O06b)
preflight ran without a GPU and was expected to exit 2, so an exit 2 caused by the two defects
above could not be told apart from the expected one (preflight prints nothing on refusal). That
README already lists real preflight probes as not done; stage B then ended at O05/B8. Next time the
cheap-pod stage runs through O06 preflight with real probes, and the GPU-free exercise checks the
individual probe results (disk, listeners), not only the exit code, before an A100 is rented.
