# Paper 1 — pilot v4: server requirements (rental 1)

- **Date:** 2026-11-18. One page to keep beside the provider console on the rental day.
- Sources: `configs/nvidia-campaign-v4-pilot.toml` `[hardware]` (the signed contract),
  preflight thresholds in `src/paper1/nvidia_qualification.py`, the pass-2c image
  (`docs/evidence/pass2c-build-2026-11/`). Provider facts are from Runpod reads of
  2026-11-18 and change by the minute.

## Required (the run stops if one is missing)

| Item | Value | Checked by |
|---|---|---|
| GPU | **1 × NVIDIA A100 SXM4 80 GB** (`nvidia-smi` name contains `A100-SXM4-80GB`). Not A100 PCIe, not A100 40 GB, not H100 | preflight |
| vCPU (cgroup) | **≥ 16** effective (cgroup quota, floored). The console figure is not it: the quota is about 0.85 × the allocated vCPU (US-MD-1 gave 13.6 for "16 vCPU"; US-WA-1 gave 27.2 for 32). Create through the API with `minVcpuCountPerGpu` 20 (`docs/evidence/stage-c-cpu-quota-2026-11/`) | preflight |
| RAM | **≥ 64 GB** | preflight |
| NVIDIA driver | **major ≥ 550** | preflight |
| Free space on `/workspace` | **≥ 100 GB** | preflight |
| Container disk | 80 GB | contract |
| Storage at `/workspace` | **200 GB** (contract `persistent_volume_gb`) | contract |
| Cloud | **Secure Cloud** (datacenter), **On-Demand**; never Spot / Interruptible / Community | rule of the study |
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:ef3fcd7f05bfb475e1eb6391a70bedb64f95a0be43ae2b0aaaa4fd5acaac2d9f` (by digest, private registry, read-only credential) | O05 / preflight — **SUPERSEDED 2026-11-20** (pass 2c `ef3fcd7f…2d9f`); use pass 2d `tuanquang1811/paper1-nvidia-harness@sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b` (`docs/evidence/pass2d-build-2026-11/PUSH.md`) | — **pass 2d SUPERSEDED 2026-11-22**: use pass 2e `tuanquang1811/paper1-nvidia-harness@sha256:e4c8867c7ede7245693f618f8a18788dcfa36fa72c368468dde1e6d3487c6e19` — **pass 2e SUPERSEDED 2026-11-22**: use pass 2f `tuanquang1811/paper1-nvidia-harness@sha256:dbf7e1fb0fe9342ea6c37714dbf0de85f9def2fcbc613d551d64c3e7bd994d60` (template `iqohd78gsq` renamed `paper1-harness-2f`, release `93aa54ac…b3a1`, `docs/evidence/pass2f-build-2026-11/`) — **pass 2f SUPERSEDED 2026-11-23**: use pass 2g `tuanquang1811/paper1-nvidia-harness@sha256:478acd922c63e4199c930720c2eb17052456ef252473ab3e446a9f9cea8b2a85` (template `iqohd78gsq` renamed `paper1-harness-2g`, release `8ab788a6…fdb8`, `docs/evidence/pass2g-build-2026-11/`) — **pass 2g SUPERSEDED 2026-11-23**: use pass 2h `tuanquang1811/paper1-nvidia-harness@sha256:66d430de3a9567652ca848e73f6ab32e355a5de478fb9dbbbffb2eb6f8bd9c67` (template `iqohd78gsq` renamed `paper1-harness-2h`, release `f054e2a9…be2c`, `docs/evidence/pass2h-build-2026-11/`) (template `iqohd78gsq` renamed `paper1-harness-2e`)
| Network | TCP 22 only (SSH over exposed TCP, key `~/.ssh/id_rsa`); no HTTP port, no Jupyter | rule of the study |
| Start command | empty (the image's ENTRYPOINT starts sshd) | image |

Serving settings are fixed inside the image and the config (vLLM 0.25.0, BF16, TP = 1,
`max_model_len` 8192, `max_num_seqs` 16, chunked prefill on, prefix cache off); nothing is set
on the console.

## Storage choice for rental 1

On 2026-11-18 A100 SXM 80 GB was in stock (Secure, 2.19 USD/h) only in US-KS-2, US-MD-1 and
US-WA-1, and none of them offers network volumes. Rental 1 therefore uses the pod's own
**volume disk of 200 GB at `/workspace`**: the models are downloaded on the A100 pod (about
21.4 GB, 30–40 min), and everything on the pod is lost at Terminate, so Terminate comes only
after `verify-copy` and the backup. If A100 SXM is in stock in a data center with network
volumes on the day, a 200 GB network volume there is preferred.

## Template (Runpod)

| Field | Value |
|---|---|
| Name | `paper1-harness-2d` (id `iqohd78gsq`; renamed from `paper1-harness-2c` on 2026-11-20 when the image became pass 2d) |
| Visibility / compute type | Private / NVIDIA GPU |
| Container image | the digest above |
| Registry credentials | Docker Hub read-only credential |
| Container start command | empty |
| Container disk | 80 GB |
| Volume disk | 200 GB |
| Volume mount path | `/workspace` |
| TCP ports | 22 |
| HTTP ports, environment variables | none |

## Money

| Item | Value |
|---|---|
| Signed ceilings | qualify 2 h / 5 USD; estimate 4 h / 10 USD; collect 24 h / 50 USD; **whole rental 36 h / 85 USD** |
| A100 SXM Secure, on-demand (read 2026-11-18) | 2.19 USD/h |
| Account | about 100 USD deposited, auto-pay off, low-balance alert at 20 USD |

## Not acceptable even if cheaper

A100 PCIe 80 GB, A100 SXM 40 GB, H100 or any other GPU (a change of hardware is a signed
decision, not a console choice); Community Cloud; Spot / Interruptible; a pod with fewer than
16 vCPU or 64 GB RAM; another provider (Vast.ai was reviewed on 2026-11-18 and is only a
fallback that needs its own signed record).

---

**Amendment 2026-11-21 (D4b).** The collect cap is **24 h / 55 USD**, not 50 USD (D4b of
`docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md`, signed 2026-11-20). The text
above is kept as written. The operator guide
(`docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md`) carries the corrected values.
