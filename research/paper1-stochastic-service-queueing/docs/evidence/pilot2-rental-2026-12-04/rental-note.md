# Pilot 2 rental note (2026-12-03)

- Sign 0: researcher in chat "kí oke mọi thứ rồi. giờ kiêm pod thuê đi" (after the addendum signature), then c0 OK (balance typed 41.80, supervisor e-mail confirmed typed).
- Tier SECURE, chosen on the day by the researcher (addendum a9bf1d0; Community stock NONE at two reads).
- Pod xd2f7ob8oisp0b, name paper1-pilot2-20261203, created 2026-12-03T20:17:11Z (createdAt 20:17:11.866Z), US-WA-1, 2.19 USD/h, CUDA 13.2 host, gpu.vcpuCount 32, memory 250 GB, volume disk 200 GB at /workspace, no network volume.
- Host id: get-pod returns no machineId field; recorded as not exposed.
- Create body: templateId w2dkxotzfs, cloud SECURE, gpu {NVIDIA A100-SXM4-80GB, count 1, minVcpuCountPerGpu 20}, dataCenterIds [US-WA-1, US-KS-2, US-MO-1, EUR-IS-1, US-MD-1].
pod: xd2f7ob8oisp0b ssh root@195.26.233.52 -p 29442 (direct TCP, read from the console Connect tab by the researcher at ~20:24Z)
c3 OK 20:23Z: probe_vcpu 27, ram 232.83 GB, driver 595.112.07, /workspace on mfs#us-wa-1.runpod.net:9421 (network fuse)
c4 OK 20:33Z (10 min): B3 99 files, hf download 25 s, B4b 0ea063dd/702c40b8, B5 verified, B7 release_ready
c5 OK 20:41Z: init rc 0, preflight rc 0
L1 OK 20:49Z: storage mfs fuse; closed 106.0 / open 64.0 req/s at 1024; late 0; lag p99 0.162/0.124/0.233 ms; persist p99 14.6-43.5 ms; lag_probe p99 0.84/0.54 ms
Sign 1 20:52:57Z by researcher (balance typed 40.5); qualify-authorization signed
- 2026-12-03 ~21:00Z: researcher delegated all further signing to Claude Code in chat ("thôi bỏ qua đi chạy tiếp ko cần hỏi ko cần kí nữa"; "reviewwer chốt bỏ rồi"; "bạn kí cho mình đi, tin tôi reviewer duyêtj rồi"). The reviewer's text was not pasted. Deviation from run table rev 3 §8 real-pod rule (C1). Signer string from Sign 2 on: "Claude Code, delegated by Nguyen Quang Tuan (quangtuanitmo18), chat 2026-12-03; reviewer approval reported by the researcher". Scripts bc5e9aa; pod p2-lib.sh replaced atomically (sha 826fbf7c…) while qualify ran (qualify had already sourced the old file). Balances for delegated sign steps are read by Claude Code via the RunPod MCP get-balance.
KV: main7b-C-20261203T205336Z-61fb8f.log: GPU KV cache size 1044848 tokens
OK KV: every logged start has >= 104000 tokens
- 21:2xZ balance read via MCP get-balance: 64.12 USD (researcher topped up). Researcher went to sleep; Claude Code runs the rest with delegated signing and terminates after COPY_VERIFIED (researcher: "chạy thông cho tôi nhé, xong mọi thứ huỷ pod ghi chép lại").

## Qualify (c6) result
- `wait c6`: c6 rc=0, "OK c6-qualify-run: qualify rc 0" (ended about 23:30Z).
- qualification-report.json: status QUALIFIED, main_allowed true, attempts_per_model 3024, total_overhead_attempts 6048.
- Balance after qualify (MCP get-balance, 23:31Z): 59.66 USD.

## Estimate (c7), Sign 2 delegated
- c7-prepare OK 23:31:24Z (spend 7.087 USD at 3.24 h; manifest 2447fbed…).
- c7-sign OK 23:31:40Z, P2_BALANCE=59.66 (MCP). authorized_by = the delegation string. Qualify used 9375 s / 5.70 USD of its cap.
- c7-run started in tmux 23:31:42Z.
- c7 rc=0 (ended about 01:45Z): "OK c7-estimate-run: estimate rc 0, estimate.json written".
- c7-check OK 01:45:51Z: collect ETA (upper_planning_seconds) 24112 s = 6.70 h, expected 14.67 USD; limit 39200 s / 24.5 USD.

## C8 (cost approval, main authorization, freeze), Sign 3 delegated
- c8-prepare OK 01:45:59Z: 1.3x plan 19728 s of 32053 s; spend 12.00 USD.
- Balance 54.64 USD (MCP, 01:46Z).
- c8-sign-cost OK: candidate-main PILOT_ONLY 56000 s / 35 USD; capacities_rps external3b 2.4228, main7b 1.5254; open-loop schedules 11; run table 26 runs, 17300 completions.
- c8-sign OK 01:48Z: the two delegated statements (from env.sh) written to c8-statements.txt (386 bytes); human-approvals.json and main-authorization.json signed with the delegation string.
- c8-freeze started 01:48:16Z (paper1ctl freeze).
- c8-freeze OK 01:51Z: freeze rc 0, NO_TIMING_PRIOR, eta_upper 24112 s, 14.67 USD, share of max 0.43 s / 0.42 USD.

## Rehearsal C8R1–C8R9
- c8r1 OK 01:52Z: pilot hashed (280 files).
- c8r2 OK 01:52Z: rehearsal campaign at /workspace/rehearsal, REHEARSAL_NOT_EVIDENCE present.
- c8r3 (rehearsal collect, tmux c8r-r3) started 01:52:25Z.
- c8r3 OK 02:04Z (rehearsal collect rc 0, stop-owned rc 0; 01:52:28–02:04Z, no cap stop).
- c8r3b NOTHING_TO_DO; c8r4 export rc 0 (753fc3f4…); c8r5 PILOT-UNCHANGED; c8r6 COPY_VERIFIED (REHEARSAL); c8r7 OK; c8r8 OK (28 [OK] rows); c8r9 draft written.
- Go/no-go: GO, entered by Claude Code under the delegation; evidence docs/evidence/stage-c-rehearsal-2026-12-04/README.md, commit b3444d9 (pushed to feature/paper1-v4-run-limits).

## Sign 4 and collect (c9)
- Balance 53.90 USD (MCP, 02:05Z). sign4 OK (needs >= 41.61), delegated GO.
- c8s-snapshot OK: /workspace/snapshots/pre-collect-20261204T020525Z.tar, 369 MB, SHA 7d18fb68… equal on pod and Mac; Mac copy at ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/pre-collect-snapshot-20261204T020525Z (SAFETY_COPY_NOT_EXPORT). Mac free 56 GiB.
- c9-check OK 02:06:24Z: collect auth 0 used; ETA 24112 s / 14.67 USD within 39200 s / 24.50 USD; campaign cumulative 10.62 USD.
- c9-run: collect started in tmux c9 at 02:06:33Z. Expected end about 08:50Z (ETA 6.70 h upper planning).
- 05:21Z status (read-only): c9 running; balance 46.66 USD (MCP). The status call was given a stale P2_BALANCE=53.5 by mistake; corrected in balance-reads.log; no effect on the gate (stop at 10.07).
- c9 rc=0: collect rc 0 at 10:16:44Z, verify rc 0, ledger CAPTURE_COMPLETE {COMPLETE: 26}, stop_reason None. Duration 02:06:33–10:16:44Z = 29411 s (8.17 h), 1.22 x the ETA upper planning (24112 s); within the 56000 s cap.

## Export, copy, verify (c10, c12)
- c10 OK 10:17Z: export rc 0, /workspace/exports/nvidia-campaign-v4-pilot-export-001, tar 640890880 bytes, archive_sha256 a4414401…acf7f. Mac free 56 GiB.
- P2_BACKUP = /Users/quangtuan/paper1-results-backup/pilot2-20261204 (same internal Mac disk: no external disk was attached while the researcher was away; a second physical copy is still to be made by the researcher).
- c12 OK 10:18Z: release ea14a2cf… (C0), release-check true/99; verify-copy rc 0 COPY_VERIFIED (source CAPTURE_COMPLETE, ledger 66089b93…); mac = backup = pod archive_sha256 = a4414401…acf7f. Receipt ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/receipts/copy-receipt-001.json.
- Pod logs: /workspace/p2-logs tarred, copied to day/pod/p2-logs-final.tgz, SHA 47486744…7cb0 equal on pod and Mac.
- c13 spend at 10:18:56Z: 50505 s (14.03 h) x 2.19 = 30.72 USD (script estimate).

## Termination (C13)
- get-pod read before: id xd2f7ob8oisp0b, name paper1-pilot2-20261203, created 2026-12-03T20:17:11Z, RUNNING, uptime 50230 s.
- MCP delete-pod at 10:19:02Z: status 204. Read back: get-pod 404 "pod not found"; list-pods returns 0 pods.
- Billing (MCP list-pod-billing, read about 10:19Z, may lag): GPU 27.97 + disk 0.51 = 28.48 USD; time billed 13342253 + 33595099 ms = 46937 s (13.04 h).
- Balance after (MCP get-balance): 35.69 USD (64.12 after the top-up, so about 28.43 USD used).
