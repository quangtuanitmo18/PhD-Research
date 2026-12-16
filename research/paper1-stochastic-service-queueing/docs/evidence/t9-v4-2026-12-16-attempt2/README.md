# T9 v4, attempt 2 (2026-12-16) — PASS (pod part)

Verdict: every pod step of the T9 v4 sheet (r26: S9 moved to the Mac container) ran and passed; the
R2 chain reached the end of the FINAL export; all four exports passed verify-copy on the Mac.
Attempt 1 (`../t9-v4-2026-12-16-attempt1/`) was INVALID (environment unfit); this attempt used the
corrected pod class.

## Environment (read from the pod, `pod/p2b-c3-hardware.txt`)
- Runpod pod `r5q6ajpy9300ks`, `cpu3g` 32 vCPU / 128 GB, SECURE, EU-RO-1, 1.28 USD/h.
- Image `tuanquang1811/paper1-nvidia-harness@sha256:8cfe7a89b2a7307590e4ddb4be8ed771ec9e6fbd11d78c08ee74faa6b7745c7f`
  via template `uqi81i3e8t`; `/opt/paper1/environment/nvidia/release.json` SHA-256 `b248208d…ab276` (matches).
- `/workspace` = 200 GB STANDARD network volume `svlrsj62a9` (fuse mount); memory.max 128e9 B; nproc 32.
- Tests commit (T9 bundle): `a400e53`. Pod created 12:56:25Z, run 13:12:54Z–18:36:32Z.

## Results (from `t9-evidence.tgz`, SHA-256 in `bundle.sha256`)
| Step | Result |
|---|---|
| P2b–P5 | pass; weights 15 s; prepare-assets 60 s, verified, execution_ready; lag p99 0.565 / 0.483 ms (limits 8.33 / 5.00 ms) |
| S3 | unit 5 passed, vLLM 2 passed, probe 9 passed |
| S4 D4/D3 | 112 passed (the local-disk persist test that failed in attempt 1 passed) |
| S4 new files | 17 passed (incl. `test_q44_replacement_installed_layout`, `test_t3_final_qualify_v4`) |
| S5 R2 chain | rc 0, 17 220 s, `exports_ok=True`; DEV, DEV-3B, top-up seed 113, FINAL through closing-check, export, verify-copy |
| S5 forced unconfirmed stop | REFUSED rows are the designed probes: collect PARTIAL, negative GPU probe `GPU_COMPUTE_PROCESS_OR_PROBE_FAILED`, second resolve `ALREADY_RESOLVED`, after resume `NOTHING_TO_RESOLVE` |
| S6, S8 | rc 0; spool PASS for every campaign (FINAL 60 units, SPOOL_VERIFIED) |
| Admission defects | 0 in all four exports |
| Session status | DEV SEALED 43 + SESSION_NOT_RECORDED 1 (seed47 OPEN-DEV RHO040); DEV-3B SEALED 20; top-up SEALED 1; FINAL FINAL_NOT_OPENED 58 |
| S7 (Mac) | spool-pull + verify-spool SPOOL_VERIFIED per campaign; stop-after-run token write/read-back ok |
| Copy + verify-copy (Mac) | SHA match; descriptor verified (104 files); verify-copy rc 0 for dev, dev-3b, dev-topup, final |

## Not run here / open for the reviewer
- `nvidia-campaign-v4-dev-replacement.*` NOT_RUN: the driver lost no DEV OPEN-DEV SELECTION run to a client
  timeout in this run, so the replacement path did not trigger on the pod (it ran in R2 run 4 on the Mac).
- `pre-FINAL-gate` NOT_RUN on the pod by design (Mac-side analysis).
- One DEV session SESSION_NOT_RECORDED (seed47 RHO040): not yet explained; expected to be the run cut by the
  forced unconfirmed stop — to confirm from the ledger.
- S9 runs in the Mac container (separate evidence); GPU-process probe answers are faked (no GPU on a CPU pod).

## Cost and cleanup
- Pod deleted 18:37Z (read-back 404); network volume deleted (list empty). Delete conditions met
  (`delete-check.log`).
- Balance 35.14 USD before → 27.70 USD after (≈7.4 USD for attempt 2, pod + volume; billing may lag).
- Large campaign copies stay outside git under `~/paper1-builds/t9-v4-2026-12-16-a2/s13/copies/`.
