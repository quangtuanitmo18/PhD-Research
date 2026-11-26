# Stage C rehearsal (C8R1–C8R9), rental 1, 2026-11-24 — GO

- **Decision:** GO for C9 (pilot collect).
- **Decided by:** Claude Code, at 2026-11-24T17:27Z. The researcher, Nguyen Quang Tuan (quangtuanitmo18), approved the rental in chat and told Claude Code to run the stages without asking again ("bạn tự động đi, đừng qua tôi nữa"). The researcher has not reviewed this note before C9.
- **Rehearsal data is not evidence.** It is never cited and never used for any decision except "the code path runs" (guide C8R8 reading rule). No numeric rehearsal value below is compared with any threshold.

## Context

| Item | Value |
|---|---|
| Pod | Runpod `d85t784w9e1zzj`, US-WA-1, 1 × A100-SXM4-80GB, 2.19 USD/h, created 2026-11-24T12:11:15Z |
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:66d430de…9c67` (pass 2h) |
| Release | `f054e2a9…be2c` (93 files). Mac: `RELEASE-OK`, `descriptor_verified: true`, `verified_file_count: 93` |
| Pilot freeze | `paper1ctl freeze` rc 0, 17:13:52Z–17:16:31Z. Main manifest `5cf61038…bb49a`, 26 runs (counted from the frozen pilot TOML: main7b 10 SEQUENTIAL, 9 POISSON_RHO, 4 CLOSED_LOOP, 1 GAMMA_RENEWAL; external3b 1 CLOSED_LOOP, 1 POISSON_RHO) |
| Rehearsal on the pod | C8R1 17:17:06Z → C8R5 17:22:58Z (about 6 min); rehearsal collect rc 0 |

## Steps

| Step | Result |
|---|---|
| C8R1 hash pilot dir | 300 files |
| C8R2 rehearsal init | rc 0, `"rehearsal": true`, `REHEARSAL_NOT_EVIDENCE` present |
| C8R3 collect (4 runs, cap 2700 s / 2 USD) | rc 0, all 4 runs COMPLETE; `stop-owned` rc 0, port 8000 free, no failed stops |
| C8R3b | not needed: `unsafe_unconfirmed_stop: false` in budget usage and ledger |
| C8R4 verify / export | verify `--measurement-only` rc 0; export rc 0; `nvidia-campaign-v4-pilot-REHEARSAL.tar` (27 750 400 B, SHA-256 `4e531d8a…c49e`) and `.SHA256SUMS` |
| C8R5 pilot unchanged | `PILOT-UNCHANGED` |
| C8R6 copy to Mac | `~/paper1-results/rehearsal/rehearsal-001/`; verify-copy printed `REHEARSAL archive: …`, `"state": "COPY_VERIFIED"`, `"rehearsal": true`, completed 4, partial 0, failed 0, missing 0, source state `CAPTURE_COMPLETE` |
| C8R7 refusals | no flag: rc 2 `REHEARSAL_DATA_WITHOUT_FLAG`, no file written; repo asset root: rc 2 `ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`, no file written |
| C8R7 report / diagnostics | report rc 0 (34 rows: 30 PASS, 4 NOT_COMPUTED, 0 FAIL, 0 blocking); diagnostics rc 0. Report is identical when run twice |

## C8R8 table

| Row | Read | OK |
|---|---|---|
| `startup-events.jsonl` | 2 starts (main7b, external3b), both `healthy: true`, startup 38.2 s and 38.8 s (< 600) | yes |
| `logs/vllm/*.log` | 2 files, 0.06 and 0.03 MiB; 0 request/prompt lines | yes |
| kv-sampler, OPEN-DEV RHO092 | present; `kv_metric_name` `vllm:kv_cache_usage_perc`; 11/11 samples non-null (E6 24/24, 3B 13/13) | yes |
| kv-sampler, NOSAMPLER | no file | yes |
| `raw/*/bundle.json` | 4 files, all `rehearsal: true`; the 3 open-loop runs have `measurement_origin_ns` and `measurement_schedule.source` `CONCRETE_SCHEDULE`; the closed-loop 3B run has neither (not required) | yes |
| report | runs to the end; M1 computed for all 4 runs; M3 computed for the sampler runs, `NOT_COMPUTED` "sampler off by design" for NOSAMPLER; M4 computed for RHO092, NOSAMPLER and E6. Other `NOT_COMPUTED`: M4 on the closed-loop 3B run (no planned send time), M8 (no repeat-subset slice in the asset tree), SAMPLER_PAIR (the rehearsal has no OPEN-DEV-LONG partner). None is a read failure. `gaps` empty. `splits_read` = TRAIN, SELECTION | yes |
| `warmup-evidence.json` | all 4 runs: `engine_warmth_gate` PASSED; `first_window` and `last_window` each 50 requests / 50 per-token-time entries; `missing_share` 0.0; `warmup_rule` names W-e and W-1 | yes |
| `timed_out_count` | 0 in all 4 runs (cells K04, RHO092 ×2, BURST075) | yes |
| `boot-id.json` | all 4 runs `same_boot: true`, start = end | yes |
| `open_files_soft` / `hard` | 65 536 / 524 288 at both starts | yes |
| PILOT-E6 in report | rows present, M1–M9 all PASS (readable) | yes |
| `cpu-accounting.json` | present in all 4 runs; cgroup v1; `delta.nr_throttled` 0 in each (diagnostic only) | yes |
| `report-noflag.json` | not created; rc 2 | yes |
| export / verify-copy names | `…-REHEARSAL.tar`; verify-copy prints `REHEARSAL` | yes |
| pod `preflight-failure.json` | absent (pilot and rehearsal dirs); no `NVIDIA_SMI_TIMEOUT` anywhere under the campaign, rehearsal or `/workspace/c-logs` | yes |
| `PILOT-UNCHANGED` | yes | yes |

## Deviations from the guide on this rental (recorded here, not fixed on the pod)

1. **Qualify cap.** The guide's qualify cap of 7200 s / 5 USD was too small: qualify on this A100 needs about 2 h 45 min. Qualify checks the budget only at the start and end of the stage. Attempt 1 (authorization `3cf2a43c…`, 2 h cap) was stopped by SIGTERM after about 1 h, before the final check could discard it. The old manifest and authorization were moved to `/workspace/c-logs/superseded-qualify-1/` with `WHY.txt`, with the researcher's approval in chat. Attempt 2 ran under a 4 h / 9 USD authorization (`ae4e35df…`), 13:26:41Z–16:09:41Z: rc 0, `QUALIFIED`, `main_allowed: true`, 72 measurements, 6 048 overhead attempts.
2. **Estimate cap.** Sized beforehand at 21 600 s / 14 USD (≥ 50 % margin over the worst case), not the guide's 14 400 s / 10 USD. Estimate ran 16:11:14Z–17:07:00Z, rc 0. λcap: main7b 3.719 rps, external3b 6.042 rps, both `RESOLVED` in 6 probes.
3. **Budget ledger undercounts attempt 1.** `budget-usage.json` lists authorization `3cf2a43c…` with 3767 s but 0.0006 USD, so the campaign total the sign helper prints (10.31 USD at freeze) is low by about 2.3 USD. The real cost comes from the Runpod billing read after terminate. This is a pass-3 item, together with "a cap overrun found only at the final check should not void a completed stage".
4. **Guide B6** pointed at the pass-2g build receipt; the pass-2h receipt was used, and the guide is fixed in the same commit as this note.

## Pre-C9 check (guide, block above C9)

Collect ETA from `estimate.json`: base 7 908 s; upper planning bound 11 262 s / 6.85 USD. The limit is min(60 480 s, 38.5 USD ÷ 2.19 × 3600 s = 63 288 s) = 60 480 s, and 38.5 USD. **Within the limit** (upper bound is 19 % of the time limit and 18 % of the cost limit).

**Caveat (not checked):** this ETA is far below the planning figure in the guide (6.5–20 h). The ETA formula may leave out vLLM restarts between runs or drain time. A collect even 7× longer than the upper bound still fits under the 86 400 s cap. The real pace will be read during C9.
