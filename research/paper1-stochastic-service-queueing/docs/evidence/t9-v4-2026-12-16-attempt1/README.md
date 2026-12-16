# T9 on the v4 image, attempt 1 (2026-12-16): INVALID, environment unfit; pod deleted

**Verdict: not a T9 result.** The R2 chain (S5) stopped at its first preflight, after 21 s, because the pod I chose cannot pass the release's real hardware probes. No release defect was shown; one test-side defect was found and fixed. A second attempt needs a different pod (below).

## Pod and cost
- Researcher's go 2026-12-16 ("oek go thuê cái pod nào rẻ rẻ thôi cũng đc"), after a price and balance read: balance 35.52 USD; `cpu3c` 0.03 USD/vCPU.
- Template `paper1-harness-v4` (`uqi81i3e8t`): image `tuanquang1811/paper1-nvidia-harness@sha256:8cfe7a89…`, other fields as `w2dkxotzfs`; read back after create.
- Pod `5hbfczhw58gywy`: `cpu3c` 32 vCPU / 64 GB, Secure, EU-RO-1, 0.96 USD/h, container disk 250 GB, no volume, `stopAt` 2026-12-17T00:30:00Z (12 h cap). Created 12:30:10Z; deleted about 12:56Z (read-back: not found). Balance after 35.21 USD (a first read; it may lag).
- Bundle at `e8521e0` (`bundle.sha256`); release SHA on the pod equals `b248208d…` (`pod/p2b-c3-hardware.txt`).

## What ran (pod times, UTC)
| Step | Result |
|---|---|
| P2b | nofile hard 524 288; 32 vCPU, `cpu.max` max (no quota); memory.max 64 000 000 000 B; `/workspace` on the container overlay (no mount) |
| P3 | bundle and receipt SHA OK; `t3-venv` with pytest 9.1.1 |
| P4 | weights 7B/3B pinned revisions, 19 s; `prepare-assets` verified, execution_ready |
| P5 | no throttling; dispatch lag p99 0.351 ms (limit 8.33) and 0.267 ms (limit 5.00) |
| S3 | probe, vllm source, unit sets: rc 0 |
| S4 D4/D3 | 111 passed, **1 error**: `test_d4_interrupt_race.py::test_execute_run_genuine_ceiling_during_await_still_records_budget_ceiling_exceeded`, a `basetemp_disk("local")` test: persist on `/root/t3-tmp-d4` (container overlay) 59.5 ms median of 3, above 20 ms |
| S4 below-marker | 15 passed, 2 failed: `test_t3_final_qualify_v4.py` (FINAL preflight refused, cause below) and `test_q44_replacement_installed_layout.py::test_name_replacement_in_the_installed_layout` (`FileNotFoundError: /workspace/t3/environment/nvidia/prepare-operator-inputs.py`) |
| S5 | `nvidia-campaign-v4-dev.preflight` **REFUSED**: `WORKSPACE_DISK_PROBE_FAILED, INSUFFICIENT_FREE_DISK, INSUFFICIENT_HOST_CPU_OR_RAM`; every later campaign NOT_RUN; `exports_ok=False` |
| S6, S8 | rc 1 (no campaign output to check) |
| S7 (Mac), copy | nothing to pull; packed evidence copied, SHA match |

## Causes
1. **`/workspace` is not a persistent mount.** The preflight's disk probe (`nvidia_qualification.py:490-546`) requires `/workspace` to be a mount. A Runpod CPU pod cannot have a pod volume disk (create-pod schema: persistent mounts are disallowed on CPU pods; a template's mount is ignored). The T9 sheet's "200 GB pod volume disk at `/workspace`" is not possible on a CPU pod. 2k used a network volume, which works.
2. **RAM 59.6 GiB < `min_ram_gb = 64`.** The `cpu3c` 32 class has 64 GB = 59.6 GiB. The sheet's fallback rule ("≥ 64 GB") did not match the preflight's unit. This choice was mine (cheaper class); `cpu3g` 32 (128 GB) passes.
3. **Test-side defect:** `tests/test_q44_replacement_installed_layout.py` found `prepare-operator-inputs.py` under the test tree; the bundle has no `environment/`. Fixed: the path follows `T3_PROJECT_ROOT` (`/opt/paper1` in the image). The container dry-run did not run this file.
4. **D4 local-disk error:** this host's container overlay persisted at 59.5 ms. Host-dependent (2k container disk: 1.5 ms). The sheet's rule applies: no rerun of that test; the reviewer decides. A new host may differ.

Why the container dry-run on the Mac did not catch 1 and 2: there the hardware is faked (marker file `/paper1-local-runner`), so the preflight's disk and RAM probes never ran for real.

## Next attempt (needs a new go: different price)
`cpu3g` 32 vCPU / 128 GB + a 200 GB STANDARD network volume at `/workspace` in the same data center (as 2k); D4/D3 basetemps on the container disk; sheet rows corrected 2026-12-16.

## Files
`t9-full-evidence.tgz` (59 entries: `t3-evidence/`, `r2-out/`, DEV preflight and qualification), `t9-evidence.tgz` (packed by `after-t9.sh`), `pod/*.txt` (P2b–P6, packed), `s7-run.log`, copy logs. Engineering evidence only.
