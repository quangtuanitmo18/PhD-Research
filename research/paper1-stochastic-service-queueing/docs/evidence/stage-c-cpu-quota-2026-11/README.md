# Stage C attempt 1 and the CPU-quota check (2026-11-20) — evidence

Two Runpod pods, both Secure Cloud, on-demand, 1 × NVIDIA A100-SXM4-80GB, image
`tuanquang1811/paper1-nvidia-harness@sha256:ef3fcd7f…2d9f` (pass 2c), template `paper1-harness-2c`.
Nothing of the pilot was run on either pod; no model was downloaded.

## Attempt 1 — US-MD-1, stopped at C3

Pod created by the researcher in the console (console showed "16 vCPU, 117 GB RAM", 2.23 USD/h
with disk). Commands run by Claude Code over SSH at the researcher's request.

| Check | Result |
|---|---|
| `nvidia-smi` | `NVIDIA A100-SXM4-80GB, 595.112.07, 81920 MiB` |
| `nproc` | 128 (host CPUs, not the container's share) |
| `/sys/fs/cgroup/cpu.max` (cgroup v2) | `1360000 100000` → quota 13.6 CPUs |
| `paper1.nvidia_qualification._probe_linux_vcpu()` in the image | **13** |
| `_probe_linux_ram_gb()` | 232.83 |
| `/workspace` | `mfs#us-md-1.runpod.net`, 120 TB free |
| O03 `release-check --descriptor-only --offline` | `descriptor_verified` true, 92 files, no errors |

The signed contract `configs/nvidia-campaign-v4-pilot.toml` sets `min_vcpu = 16`, and preflight
refuses `vcpu_count < min_vcpu` (`src/paper1/nvidia_qualification.py:2306`; read from code, preflight
itself was not run). The pod was terminated by the researcher before C4.

## CPU-quota check — US-WA-1

Pod `8pl0q43lfgl319`, created by Claude Code through the Runpod MCP at the researcher's request
("b cứ thử xem lại region khác xem ra 16 ko check đi"), 10 GB volume disk, placed in US-WA-1 out of
the data centers that showed stock except US-MD-1. Create response: `gpu.vcpuCount` 32,
`gpu.memory` 250. Read with `exec-pod`, then deleted (HTTP 204) and `list-pods` read back empty;
about 4.5 minutes, about 0.17 USD.

| Check | Result |
|---|---|
| `nvidia-smi` | `NVIDIA A100-SXM4-80GB, 595.112.07` |
| `nproc` / affinity | 256 / 256 |
| cgroup | v1: `cpu.cfs_quota_us` 2720000, `cpu.cfs_period_us` 100000 → 27.2 CPUs |
| `_probe_linux_vcpu()` in the image | **27** (passes 16) |
| `_probe_linux_ram_gb()` | 232.83 |

## Reading

- The quota differs by host: 13.6 on US-MD-1, 27.2 on US-WA-1. Both equal 0.85 × the vCPU count
  Runpod allocates (16 and 32). This ratio is inferred from two points, not documented by Runpod.
- The console's "16 vCPU" is a floor, not what a pod gets, and the effective quota is below it.
- The REST create call takes `gpu.minVcpuCountPerGpu`, a placement filter the console does not
  offer. With 20, the quota would be at least 17 under the 0.85 ratio; C3 still measures it.
- Decision (researcher, 2026-11-20): keep `min_vcpu = 16`; on the A100 day the pod is created
  through the MCP with `minVcpuCountPerGpu: 20` (still a per-action yes in chat). No change record
  is needed for the threshold.
- Still open for DEV, not blocking the pilot: two rentals may get different quotas (17 vs 27),
  which matters for R4.12 (same hardware class across DEV and FINAL). Candidate for the next image:
  record the quota and cgroup `cpu.stat` throttling per run (v1 and v2 paths), and cap
  OMP/MKL/tokenizers threads. The pass-2c image sets none of these.

## Account note

The Runpod MCP had first been signed in to a different account than the console (its `list-pods`
was empty while the researcher's pod ran, and a create returned HTTP 402, low balance). After the
researcher signed in again, the account shows template `paper1-harness-2c` with id `iqohd78gsq`
(same image digest, registry credential `cmwo2l1xq000r9p2rpezodu4d`, secret `RUNPOD_SECRET_SSH_KEY`,
80 GB container disk, 200 GB volume at `/workspace`, port 22/tcp). The id `xjgz7nwe0v` in
`docs/evidence/stage-b-2026-11/` belongs to the other account.
