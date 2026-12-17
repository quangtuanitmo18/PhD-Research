# Reduced T9 on image 084c5cc5 (release 67d562f3…), 2026-12-17

Engineering evidence on a CPU pod with the fake vLLM engine: not NVIDIA evidence, not a scientific result.
Reviewer round 35 A (reduced T9; replaces round 34 E). Sheet: `docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md` §3.2.

**Verdict: PASS on every pass condition of §3.2.** Pod and network volume deleted after the three conditions held.

## Pod, cost, approvals

- Runpod pod `nl9zxcr6wwvrfs`, `cpu3g` 32 vCPU / 128 GB, SECURE, EU-RO-1, template `mtqg07i5m1`, image
  `tuanquang1811/paper1-nvidia-harness@sha256:084c5cc57e1126cb8370f0d1006257ff0186e1f0dadeffbd75ba96f1e81d4c01`
  (read back from the create). `/workspace` = 200 GB STANDARD network volume `2ssj5iao22` (fuse,
  `pod/p2b-c3-hardware.txt`); nproc 32, memory.max 128e9 B; release.json on the pod `67d562f3…` = the bundle's.
- Price and balance read just before the create (Runpod MCP): `cpu3g` 0.04 USD/vCPU/h = 1.28 USD/h compute (+0.03
  storage = 1.31 effective), balance 27.63 USD. go-check: expected 3.34 h (4.38 USD), hard cap 6 h (7.86 USD), rc 0.
- Researcher's go (chat, 2026-12-17): "cho go chạy hthuwr luôn khi đạt nhé"; deletion authorised in "đúng r cho phép chứ".
- RUNNING 16:03:47Z (create response) → deleted 18:25Z (get-pod 404); hard cap was 22:03Z. Network volume deleted
  (list empty). Balance after: 24.53 USD, so the bill is about 3.10 USD (2.36 h × 1.31; billing reads can lag).
- Host load average 39.6 at P2b (16:09Z), about 10 at 17:04Z; see host-screen below.

## Bundle

- T9_COMMIT `81afc4d`; `t3-tests.tgz` SHA-256 `90b02940…0d61`; build receipt `c7ceada5…943c`
  (`mac/bundle.sha256`). Scripts `docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts/` and the round-26 set; their
  SHA-256 on the pod in `pod/p6-start.txt`.

## Real times

| Step | UTC / wall | Expected (sheet) |
|---|---|---|
| R1 P2b | 16:09Z, rc 0 | 0.1 h |
| R2 P3, P4 (weights 19 s, prepare-assets 64 s, FULL_WEIGHTS_READY), P5 (lag p99 0.465 ms vs 8.33 ms) | 16:09:56–16:14Z | 0.3 h |
| R3 S3 | 16:14:45–16:14:59 (14 s) | 0.1 h |
| R4 S4 | 16:14:59–17:12:58 (3 479 s): D4/D3 590.8 s, below-marker files 2 885.9 s | 1.12 h |
| R5 DEV init → freeze | 4 211 s window incl. R5r (to 18:23:09Z): init 8.7, preflight 43.5, qualify **1 854.1**, estimate 1 010.5, candidate-main 84.4, freeze 117.1 s | 0.98 h |
| qualify per model (launch-log names, 1 s) | probes 28.1 s, main7b **910 s**, external3b **916 s**; qualify ended 17:44:55Z | — |
| R5r S5r | rehearsal collect 1 062.9 s; init 3.6, stop-owned 0.8, verify 0.8, export 4.1, verify-copy 1.2 s | 0.34 h |
| R7 pack | ended 18:23:10Z, PACKED seen 18:24:48Z | 0.2 h |
| R8 copy, mac-steps, delete-check | 18:24:48–18:25Z | 0.2 h |
| **Pod total** | **2.36 h** RUNNING → deleted | 3.34 h expected, 6 h cap |

Container dry run (amd64 emulated) for comparison: qualify 1 877.1 s, estimate 1 026.3 s, S5r 1 093.4 s, S4 3 305 s.

## Pass conditions (§3.2)

| Condition | Result | Source |
|---|---|---|
| S3: probe 9, vLLM 2, unit 5 passed | 9 / 2 / 5 passed, rc 0 ×3 | `t9-evidence.tgz` t3-evidence/s3-*.log |
| S4 D4/D3: 112 passed (as T9 attempt 2) | **112 passed** in 590.8 s, rc 0; `test_slow_write_does_not_delay_sends` passed here (it failed only under emulation) | t3-evidence/d4-pytest.log |
| S4 below-marker files incl. `test_t3_final_qualify_v4.py --gate` (12 blocks): 17 passed | **17 passed** in 2 885.9 s, rc 0 | t3-evidence/s4-new.log |
| qualify-check: QUALIFIED, 144 rows, 134 server starts | QUALIFIED; 144 rows (72 per model; 36 per cell; A/B/C 48 each); blocks 0–11 in every cell; 134 launches = 134 launch logs in the qualify window; event integrity ok | `pod/qualify-check.json` (report `d36a3a62…21f8`) |
| rehearsal-check: every fact as required | PASS; every step PASS; `cap_stop` false, `unsafe_unconfirmed_stop` false, the other facts true | `pod/rehearsal-check.json` |
| host-screen `n_blocks` 12 in every cell (description only) | HOST_OK; n_blocks 12 ×4; sd log(B/A) latency 0.0006–0.0024, makespan 0.0011–0.0030 (threshold 0.025) | `mac/host-screen-pod.json`, `mac/host-screen-export.json` |
| pod rc | s3-probe, s3-vllm, s3-unit, d4, s4-new, s5-dev, qualify-check, rehearsal-check: all rc=0 | `mac/mac-steps.log` |

## B.2: export through verify-copy and the Mac tools

The DEV rehearsal export (`nvidia-campaign-v4-dev-REHEARSAL.tar`, SHA-256 `dc816dcf…5f03`) holds the 144-row
`qualification/qualification-report.json`, SHA-256 equal to the pod's DEV report (`d36a3a62…`, `mac/export-check.json`).
On the Mac copy: verify-copy COPY_VERIFIED (rehearsal); `measurement_report_v4` without `--rehearsal` refused rc 2,
with it rc 0; `diagnostics_v4 --rehearsal` rc 0; `mr-mac.sh host-screen` HOST_OK n_blocks 12; `wp5_attest.abc_check`
(G1 (c)) passed for both models (`export PASS`). Not run on it: `wp5_attest --gate G1` as a whole (needs a DEV fit) and
`runtime-sha` (needs all four campaigns).

## Delete conditions

`delete-check`: (1) evidence archive copied and SHA-256 matched, `COPIED` touched; (2) the DEV rehearsal export passed
verify-copy (1 of 1); (3) copied-file list printed (`mac/copied-files.txt`). DELETE CONDITIONS MET; then delete-pod 204,
get-pod 404; delete-network-volume 204, list empty.

## S9 not rerun (round 35 B.5)

S9's code and the release files it uses are unchanged except the qualify (`nvidia_qualification.py`, `release.json`;
`git diff --stat 833f431 dd90185 -- src configs environment analysis`). S9 evidence: image `8cfe7a89`, attempt 4
(`543c55e`). The 12-block qualify is exercised here by R4 and R5.

## GPU answer

The GPU answer is fake (CPU pod, fake vLLM); the reduced chain has no forced stop, so the `nvidia-smi` stub was copied
(`pod/p6-start.txt`) but not used. GPU identity fields are seam answers.

## B.1: each check of the full T9 → image

Release diff `833f431..dd90185` (`src configs environment analysis`): `release.json` and `nvidia_qualification.py`
only (overhead gate, `run_qualification`, qualify fixtures and probes; the preflight and `_probe_foreign_gpu_pids` are
not touched). Old evidence: `docs/evidence/t9-v4-2026-12-16-attempt2/` (image `8cfe7a89`, release `b248208d`).

| Check of the full T9 | Image | Why the old evidence holds / note |
|---|---|---|
| P2b–P5 | **084c5cc5** | rerun |
| S3 | **084c5cc5** | rerun |
| S4 D4/D3 + three below-marker files (incl. 12-block FINAL qualify) | **084c5cc5** | rerun |
| S5 DEV init → freeze (12-block qualify), S5r, rehearsal-check | **084c5cc5** | rerun |
| S5 DEV collect, forced unconfirmed stop, negative probe, resolve, loss-check | 8cfe7a89 | collect, campaign, runtime, resolve code unchanged; GPU probe outside every hunk |
| S5 DEV-3B | 8cfe7a89 | same `run_qualification` as DEV's. **Gap:** DEV-3B freeze with the pilot-2 timing prior (test driver `bcd82c3`) has run on no image; same `freeze --timing-prior` path as DEV's, run here |
| S5 top-up, FINAL qualify / collect / closing-check / export / verify-copy | 8cfe7a89 (FINAL qualify at 12 blocks: R4) | campaign, export, closing code unchanged |
| S6 `runtime_sha256` per campaign | 8cfe7a89 | preflight code unchanged |
| S7 spool pull with the real `mr-mac.sh` | 8cfe7a89 | spool code and those steps unchanged |
| S8 session states, admission defects, spools | 8cfe7a89 | code unchanged |
| S9 | 8cfe7a89 (attempt 4) | not rerun (B.5) |
| S10–S12 pack, copy, verify-copy, delete | **084c5cc5** (one export: the DEV rehearsal's) | the four R2 exports' verify-copy: 8cfe7a89 |
| host-screen | **084c5cc5** | new check |

## Not verified

- Per-model qualify times of DEV-3B, top-up, FINAL and replacement on real hardware (P1 §8 item 21).
- The hard-cap kill path (not reached). Real GPU, real vLLM.

## Files

`t9-evidence.tgz` (+ `.sha256`): pod evidence (t3-evidence, pod). `pod/`: P2b–P6 outputs, qualify-check.json,
rehearsal-check.json. `mac/`: Mac logs, copy and delete checks, host-screen outputs. The rehearsal export (124 MB) stays
in `~/paper1-builds/t9-v4-reduced-2026-12-17/mac-home/` and is not committed (rehearsal: never evidence for a decision).
