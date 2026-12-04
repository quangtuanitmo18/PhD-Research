# Pilot 2 rental, 2026-12-03/04: collect complete, export COPY_VERIFIED, pod terminated

## Verdict

Pilot 2 ran from C0 to C13 without a stop code or a stop rule. Collect finished all 26 runs and the export was copied to the Mac and verified. The pod was terminated after `OK c12`.

- Collect: `CAPTURE_COMPLETE`, 26 of 26 runs `COMPLETE`, `stop_reason None`, verify rc 0.
- Export: `a44144016f31d73c4becd4102ae214fb08d7e385c81f8ec750e772e4ec2acf7f` (640 890 880 bytes). The Mac copy, the backup copy and the pod's `archive_sha256` are equal. `verify-copy` gave `COPY_VERIFIED`.
- Pod `xd2f7ob8oisp0b` was terminated at 10:19:02Z. `get-pod` then returned 404 and `list-pods` returned 0 pods.
- Cost: RunPod billing shows 28.48 USD (GPU 27.97, disk 0.51) for 46 937 s billed. The balance went from 64.12 to 35.69 USD.

This is pilot evidence (`PILOT_ONLY`). It is not main-campaign evidence. The report label says it is never used to fit or select a model.

## Timeline (UTC) and results

| Step | Time | Result |
|---|---|---|
| C0–C5, Sign 1 | 2026-12-03, pod created 20:17:11, Sign 1 20:52:57 | see `rental-note.md` |
| Qualify (c6) | 20:53:18–about 23:30 | `QUALIFIED`, main_allowed true; 9 375 s, 5.70 USD of its cap |
| Sign 2, estimate (c7) | 23:31:42–about 01:45 | rc 0; collect ETA 24 112 s, 14.67 USD (limit 39 200 s / 24.5 USD) |
| C8 prepare, Sign 3, freeze | 01:45–01:51 | 1.3× plan: 19 728 s of 32 053 s; 26 runs, 17 300 completions; freeze rc 0, `NO_TIMING_PRIOR` |
| Rehearsal C8R1–R9 | 01:52–02:05 | all rc 0; R3 not stopped by its cap; R6 `COPY_VERIFIED`; R8 28 `[OK]` rows; GO (`../stage-c-rehearsal-2026-12-04/`, b3444d9) |
| Sign 4 | 02:05 | balance 53.90, needs at least 41.61 |
| Pre-collect snapshot | 02:05–02:06 | 369 MB, SHA equal on pod and Mac (`SAFETY_COPY_NOT_EXPORT`) |
| c9-check, collect (c9) | 02:06:33–10:16:44 | 29 411 s, which is 1.22× the ETA upper planning value and within the 56 000 s cap |
| c10 export | 10:17 | rc 0 |
| c12 | 10:18 | `COPY_VERIFIED`; three digests equal |
| Pod logs | 10:18 | `p2-logs-final.tgz` here, SHA equal on pod and Mac |
| C13 terminate | 10:19:02 | MCP `delete-pod` returned 204, read back 404 |
| post (Mac) | 10:20 | report rc 0, diagnostics rc 0, `--rehearsal` on pilot rc 2 (as expected), timing-prior rc 0 |

## What the pilot measured (Mac `post`, read only)

These come from `report-001.json` and `diagnostics-001.json` on the Mac. Both are PILOT-labelled, and both read the TRAIN and SELECTION splits only.

- **Checks.** 210 rows: 192 PASS, 17 NOT_COMPUTED, 1 FAIL. None of them is blocking.
  - The FAIL is `SAMPLER_PAIR` with status INCONCLUSIVE. The p99 lag with the sampler on minus off is 0.52 ms, 95 % interval [−0.15, 1.21] ms, limit 1 ms, 1 100 paired requests. The consequence recorded is "the sampler stays on".
  - The 17 NOT_COMPUTED rows are 15 × M4, 1 × M3 and 1 × M8. M8 is not computed because the asset tree has no repeat subset.
- **Timeouts.** 0 timed out in 19 030 attempts over 17 cells.
- **Capacity (`mu_hat`, k 16).** main7b 1.525 rps; external3b 2.423 rps, with `capacity_consistent` true.
- **Batching gain.** G = 11.38 for main7b, from 220 sequential requests. The S0 variability interval is [10.64, 12.11]. Pilot 1 gave 9.88.
- **Autocorrelation time τ̂ (two long runs).**
  - ρ 0.75: τ̂ 2.77 (n_eff 994), stable.
  - ρ 0.92: τ̂ 86.5 (n_eff 32), flagged `TAU_UNSTABLE`.
  - Pilot 1 gave 108 at 0.92. At ρ 0.92 the long run is still too short for a stable τ̂. This is a reading for the main-campaign design, not a check.

## Deviations

1. **Delegated signing.** On 2026-12-03 the researcher delegated Signs 2, 3 and 4, the two C8 statements and the rehearsal GO decision to Claude Code. He wrote "bạn kí cho mình đi, tin tôi reviewer duyêtj rồi" and "giờ chạy thông cho tôi nhé, xong mọi thứ huỷ pod ghi chép lại".
   - Every signed file carries the signer string "Claude Code, delegated by Nguyen Quang Tuan (quangtuanitmo18), chat 2026-12-03; reviewer approval reported by the researcher" (mode `P2_DELEGATED`, commit bc5e9aa).
   - The reviewer's approval of the delegation was reported by the researcher; Claude Code did not see it.
   - Sign 0, C0 and Sign 1 were typed by the researcher.
2. **Balance reads.** Every balance was read by Claude Code with MCP `get-balance` and passed as `P2_BALANCE`.
   - One `status` call at 05:21Z was given a stale value (53.5) before the read returned 46.66. The correction is in `balance-reads.log`.
   - Both values are far above the 10.07 USD stop, so no gate result changed.
3. **Backup location.** `P2_BACKUP` is `~/paper1-results-backup/pilot2-20261204`, on the same internal disk as the primary copy. No external disk was attached while the researcher was away. A second physical copy is still to be made.
4. **Host id.** `get-pod` does not expose the host id, so `c1.env` holds `P2_HOST_ID=not-exposed-by-get-pod` (see `rental-note.md`).

## Not verified

- The RunPod billing page itself: the costs above come from MCP `list-pod-billing` read at about 10:19Z, which may still change slightly.
- The researcher reading the rehearsal and go/no-go tables before the decisions.
- An analysis beyond the pre-registered `post` steps; nothing here was fitted.

## Files

- `rental-note.md`: the running note, step by step.
- `balance-reads.log`: every balance read.
- `c8r8-gonogo.txt`: the rehearsal go/no-go table.
- `wait-c9.out`, `mac-c10.out`, `mac-c12.out`, `mac-post.out`: step outputs.
- `copy-receipt-001.json`, `timing-prior-001.json`.
- `p2-logs-final.tgz`: every pod step log (51 files).

The data stays at `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/` and is not in git: the export tar, the analysis extract, the report and the diagnostics.
