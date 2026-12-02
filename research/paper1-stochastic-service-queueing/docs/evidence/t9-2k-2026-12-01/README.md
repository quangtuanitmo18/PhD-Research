# T9 on image 2k (2026-12-01/02): chain and scenarios green; 5 of the 112 D4/D3 tests failed on the network-volume basetemp

This T9 ran on a Runpod CPU pod after the researcher approved both the push and T9 ("Duyệt cả hai"). The region changed from EUR-IS-1 to EU-RO-1 on his word ("Chuyển EU-RO-1"). The run followed the CPU-pod sheet §16 (`docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md`): hard cap 10 h, must-show list M1–M8. The scripts are the dry-run set (`docs/evidence/t9-2k-dryrun-2026-11-30/scripts/`), from bundle commit `3dec3ec`.

**Verdict for the reviewer: M1, M2, M3, M4, M6 and M7 pass. M5 has 5 failures, and two M8 findings are recorded.**

- **Main run green (rc-main 0, 13 passed).** This covers the production qualify, the full rental-day chain under `--gate`, the three estimate scenarios, the in-process forced-error test and the seven scenario-file unit tests. This is the first T9 where the scenarios pass; on 2j they failed on a client limit of about 8 req/s.
- **D4/D3 tests (rc-d4 1): 107 passed, 5 failed.**
  - All five are timing-sensitive tests, and all five ran with their basetemp on the fuse network volume `/workspace`. That choice was made in `run-t9.sh`, not by the sheet.
  - They were not rerun, per the sheet. Analysis is below; the reviewer decides.
- **M1 (N7) and M2 (ceiling, 3 interleaved runs per disk) pass.**

| Item | Value |
|---|---|
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0…9528` (2k, pushed 2026-12-01, private). Template `w2dkxotzfs` (`paper1-harness-2k`) |
| Release | `ea14a2cf…24ff`, 99 files. Matched on the pod (P2b) and by verify-copy on the Mac (C8R6) |
| Pod | `rguzt0nhzgl8kh`: `cpu3g` 32 vCPU / 128 GB, Secure, EU-RO-1, 1.28 USD/h, created 2026-12-01T18:52:30Z |
| Volume | `4gjb5ywi0r`: 200 GB STANDARD, EU-RO-1, at `/workspace` (fuse `mfs#euro.runpod.net`) |
| Earlier attempt | `cpu3g` 32 in EUR-IS-1 was refused for capacity 12 times over about 2 h. Its empty volume `x19d5afg5c` was deleted on the researcher's word, and the read-back showed it gone |
| Host | cgroup v2, `cpu.max` max, memory 128 GB, nofile hard 524288. Host load average 37–40 on 32 vCPU from other tenants (P2b) |
| Code under test | The image's `/opt/paper1`. `/workspace/t3` came from `t3-tests.tgz` (commit in `pod/tests-commit.txt`, sha in `pod/bundle.sha256`) |
| Timeline (UTC) | Pod 18:52:30. P2b–P5 18:55–19:00. `run-t9.sh` 19:01:12, step 1 19:01:42–19:28:54. D4/D3 tests until 19:57:54. Main pytest 19:57:54–23:57:57 (3 h 59 min 58 s). Wrap-up 23:58:17–23:58:59. PACKED, copied and SHA-matched about 00:00. Pod and volume deleted about 00:01 |
| Cost | Balance went from 48.52 to 41.81 USD (`get-balance` before the pod and after deletion), so **6.71 USD** for pod and volume. `list-pod-billing` showed 5.42 USD up to the 23:00–00:00 bucket; the last partial hour was not yet billed at read time |
| Evidence | `t9-evidence.tgz` `647b2f3b…fb7d` (730 files) and `t9-traces.tgz` `f8b5f255…bab6` (119 files). Both matched on the pod and the Mac (`pod/packed.txt`, `pod/sha256-mac.txt`). Kept in `~/paper1-builds/t9-2k-2026-12-01/`; the rehearsal export is in `~/paper1-results/rehearsal/t9-2k-2026-12-01/`. `list-pods` and `list-network-volumes` read back empty, and `get-pod` returns 404 |
| Prompt scan | `prompt-scan.txt` is empty: no packed file holds prompt text |

## Pre-run (all passed; `pod/`)

- **P2b:** C3 nofile hard 524288; 32 vCPU; `cpu.max` max; 128 GB; `/workspace` on its own fuse mount. The release matched; there was no local-runner marker, so fake hardware was unset (`t3-env.txt`).
- **P3:** SHA OK; pytest 9.1.1.
- **P4:**
  - weights 20 GB in 18 s;
  - `REVISION` digests `0ea063dd…` (7B) and `702c40b8…` (3B);
  - `prepare-assets` rc 0 in 64 s: `verified`, `execution_ready`.
- **P5 (`lag_probe` baseline, M6):**
  - dispatch lag p99 0.548 ms at 6 rps (limit 8.33) and 0.448 ms at 12 rps (limit 5.00);
  - sleep overshoot p99 under 0.1 ms;
  - 9 cgroup and mount probe tests passed.

## M1: N7 on both disks (`step1/n7-*.jsonl`)

| Disk | Rate (req/s) | Late at gate | Dispatch lag p99 (ms) | `persist()` median / p99 (ms) | `record_age_max_ms` |
|---|---|---|---|---|---|
| network volume | 4.61 / 4.27 / 6.73 | 0 / 0 / 0 | 0.058 / 0.105 / 0.316 | 263 / 376, 240 / 328, 278 / 343 | 1 334, 1 246, 1 335 |
| container disk | 4.61 / 4.27 / 6.73 | 0 / 0 / 0 | 0.056 / 0.199 / 0.292 | 1.50 / 1.73, 1.52 / 1.89, 1.50 / 1.69 | 996, 1 000, 999 |

**M1 passes:** 0 late sends, and lag p99 well under 1 ms at 6.7 req/s on the network volume. Writing the record is about 170 times slower on the network volume. Because of D4, that time stays off the send path.

## M2: closed-loop ceiling, three interleaved runs per disk (`step1/ceiling-compare.json`)

| Tokens | Network volume runs (req/s) | Median | Spread | Container disk runs | Median | Spread | Network vs container |
|---|---|---|---|---|---|---|---|
| 1 024 | 201.41, 205.85, 210.98 | 205.85 | 4.6 % | 202.87, 199.36, 204.30 | 202.87 | 2.4 % | **+1.5 %** |
| 32 | 913.43, 902.83, 923.30 | 913.43 | 2.2 % | 907.96, 905.35, 923.39 | 907.96 | 2.0 % | **+0.6 %** |

**Verdict `WITHIN_5_PERCENT`: M2 passes.** Run order was network, container, network, container, network, container (`step1/step1.log`).

`persist()` from the ceiling tool, 200 calls per run:
- network volume: median 74–75 ms, p99 95–118 ms, max 106–160 ms;
- container disk: median 0.22–0.24 ms, p99 0.57–0.60 ms.

## M3: full chain and the three scenarios (`junit.xml.gz`, `pytest.log.gz`; rc-main 0, 13 passed)

| Test | Result | Time (s) |
|---|---|---|
| `test_production_qualify_on_the_fake_engine` | passed | 1 064 |
| `test_full_rental_day_chain_on_linux` | passed | 9 668 |
| `test_estimate_unresolved_on_a_forced_error_rate` | passed | 1 678 |
| `test_estimate_replicates_disagree_when_replicate_2_is_slower` | passed | 708 |
| `test_estimate_stops_on_a_check_probe_timeout` | passed | 1 169 |
| `test_forced_error_rate_is_unresolved_through_the_real_runtime` (in-process) | passed; reason `COMPLETION_RATIO_BELOW_099`, as designed (D3) | 99 |
| The seven scenario-file unit tests, including both cap-on-the-wire tests | passed | under 4 each |

**Chain stages** (`chain-logs/timings.json`):

| Stage | Time (s) |
|---|---|
| qualify | 1 120 |
| mid-estimate `/metrics` fault | 653 |
| estimate | 5 949 |
| freeze | 171 |
| rehearsal | 454 |
| reduced pilot | 429 |
| SIGKILL, `stop-owned`, resume | 645 |
| E1 | 187 |

**Cap on the wire:** the post-check R3 passed (`post-checks.json`, `checks`).

**Scenario logs** (`scenario-logs/`):
- **Unresolved and disagree:** both refused at `CAP_REP_STATUS_RESOLVED…`, as designed.
- **Hard overload:** `CHECK_PROBE_HARD_OVERLOAD: MODEL_OR_SERVER_ERROR` at 4.46 rps (0.80 × λ̂).
- **Scenario fixture's own qualify:** λ̂ 5.575 rps, replicate difference 0.13 %.

## M4: estimates per replicate (`d4-extract.json`, `per_replicate`; `replicate-diffs.txt`)

| Capacity file | Rep | Status | D16 at stop / target | Attempts used / budget | Share of time at c = 16 | Read errors | Poller join timed out |
|---|---|---|---|---|---|---|---|
| chain `capacity-main7b` (λ̂ 3.024, diff 0.48 %) | 1 | RESOLVED | 1 600 / 1 600 | 1 728 / 3 432 | 0.990 | 0 | no |
| | 2 | RESOLVED | 1 600 / 1 600 | 1 734 / 3 432 | 0.990 | 0 | no |
| chain `capacity-external3b` (λ̂ 2.935, diff 0.015 %) | 1 | RESOLVED | 1 600 / 1 600 | 1 734 / 3 432 | 0.990 | 0 | no |
| | 2 | RESOLVED | 1 600 / 1 600 | 1 726 / 3 432 | 0.990 | 0 | no |
| scenarios `capacity-main7b` (λ̂ 5.575, diff 0.13 %) | 1 | RESOLVED | 1 600 / 1 600 | 1 736 / 3 432 | 0.984 | 0 | no |
| | 2 | RESOLVED | 1 600 / 1 600 | 1 737 / 3 432 | 0.984 | 0 | no |
| in-process forced error (DEV) | 1 | UNRESOLVED `COMPLETION_RATIO_BELOW_099` | 150 / 150 | 291 / 532 | 0.912 | 0 | no |
| | 2 | UNRESOLVED `COMPLETION_RATIO_BELOW_099` | 150 / 150 | 293 / 532 | 0.901 | 0 | no |

- Every replicate stopped early at the target, with about half its attempt budget used.
- The share of time at c = 16 was 0.98–0.99. On 2j it was 0.62.
- Over 6 capacity files and 25 run-timings files: read errors 0; no poller join timed out; every run-timings file has `record_age_max_ms`, and the maximum is 1 255 ms (none over 30 s).
- The rehearsal copies of the chain's capacity files are identical to the chain's own.

## M5: D4/D3 tests in the image (`d4/`; rc-d4 1, 107 passed, 5 failed, 28 min 55 s)

Basetemp was `/workspace/t3-tmp-d4`, on the fuse network volume, as chosen in `run-t9.sh`. The failing tests:

| Test | Observed | Reading (inferred from the logs, not verified by a rerun) |
|---|---|---|
| `test_d4_o4_confirmed_timeout::test_late_stop_owned_s1_s2_repeated[before]`, `[after]`, `[direct6072]` | `{'state': 'PARTIAL', 'late_finished': False, 'fired_before': False}`, 15 s each | The run ends PARTIAL as designed. The late `stop_owned` did not finish within S1's wait. S1 writes the ledger, `budget-usage.json` and the lock files on fuse, and one write there takes 75–280 ms (M1, M2). Most likely the late stop is still writing when S1 checks |
| `test_d4_interrupt_race::test_execute_run_genuine_ceiling_during_await_still_records_budget_ceiling_exceeded` | `BudgetExceededError` at `stage_boundary`: 0.110 s elapsed against the 0.1 s budget | `stage_boundary` writes the record synchronously, as signed in D4 §3.1. One fuse write of about 75–110 ms uses up the test's 0.1 s budget before the await phase that the test targets |
| `test_d4_closed_loop_stop::test_the_stop_fires_late_by_at_most_the_interval` | UNRESOLVED `D16_BELOW_TARGET`: D16 11, μ16 58.8 rps, 1 032/1 032 completed. With 0.05 s service and k = 16, about 320 rps is expected | **A real finding.** With the campaign on the network volume, the per-request writes that remain on the request path (trace and observations) limit the closed-loop refill to about 59 rps. The server then seldom holds 16 running. At a real 7B rate (about 3 rps, λ̂ 3.02 above) this limit is about 20 times higher than needed, and M2 shows no difference at 205 rps with 1 024 tokens. The open question is the margin at short-output, high-rate cells |

None of the five was rerun on the pod. A rerun with basetemp on the container disk (`/root`) would separate "fuse write time" from "D4 defect". The reviewer decides whether that rerun is needed and where (Mac container or the next pod).

## M6: T6, unit tests, post-checks

- **T6 stop tally** (`server-stop-tally.json`):
  - 230 servers launched in all record dirs; every one was signalled and reached its `finally` end;
  - 0 not finished, 0 stale pid files.
- **Linux unit tests** (`unit-pytest.log`): 5 passed (signal mid-command, SIGKILL, holding the port, handler raises).
- **Post-checks** (`post-checks.json`): all five checks true:
  - no orphan, port free, `stop-owned` rc 0;
  - W-1 window counts recorded for every run;
  - `warmup_rule` names W-1;
  - R3 cap on the wire;
  - the rehearsal export holds the workload manifest and inventories, chained to the freeze pin.
- **Pilot ledger:** the STARTED and PARTIAL entries are the chain's designed SIGKILL and fault runs.
- **`persist()` on both disks and the `lag_probe` baseline:** M1, M2 and P5 above.
- **`record_age_max_ms`:** at most 1 255 ms (M4).

## M7: Mac side (C8R6–C8R7)

- Copy with SHA match before deletion: both archives matched, and `COPIED` was touched before any delete.
- verify-copy rc 0, `RELEASE-OK`, `descriptor_verified` true, 99 files.
- The three workload members were extracted.
- The negative checks gave rc 2 as required:
  - no flag;
  - repo root (`ASSET_ROOT_NOT_CAMPAIGN_INVENTORY`).
- report and diagnostics both rc 0.
- `budget_record` was present in 4 of 4 report runs, each with run-timings v2 and `record_age_max_ms` 1 044–1 078 ms.

## M8: steps outside the sheet (findings)

1. **Region change.** EUR-IS-1 had no `cpu3g` 32 capacity for about 2 h. The researcher approved EU-RO-1 and the deletion of the first, empty volume. Pod class and size are unchanged.
2. **Mac SSH reads during the run.** These were not a sheet step. Times are approximate, from file times.
   - About 20:06Z: the D4/step 1 output was copied to `d4/live-analysis-during-run.txt`. This was during the production qualify test, after its preflight.
   - About 22:53Z: one progress read, near the end of the chain.
   - From then on, the Mac waited 30 min (`sleep 1800`) so as not to open SSH during the scenario fixture's preflight (F1). After that it only checked `test -f /workspace/PACKED` every 2 min.
   - No command changed pod state.
3. **D4 basetemp.** `run-t9.sh` put the D4/D3 tests' basetemp on `/workspace`, the network volume. The sheet does not name the disk. This choice is what exposes the five failures above.
