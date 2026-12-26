# SDD ledger — plan: /Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v4-run-limits/research/paper1-stochastic-service-queueing/docs/plans/2026-11-29-paper1-d4-persist-off-send-path-plan.md

Spec: research/paper1-stochastic-service-queueing/docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md (SIGNED 2026-11-29, 8cd335d)
Branch feature/paper1-v4-run-limits; plan BASE 240bc13. Stop after final review; no release re-cut/build/push of images.

## Pre-flight scan
| Pair / task | Produces vs consumes | Finding |
|---|---|---|
| T1→T2 | BudgetRecordWriter(write_once) / watchdog persist_now returns snapshot | write_now returns None; snapshot must come from watchdog |
| T2→T3 | "write step slowed" patch point | plan names no patchable method |
| T2→T5 | close() | consistent |
| T2→T6 | run-timings v2 keys | consistent |
| T3→T4 | tracer + state_lock hook | T4 may reuse; consistent |
| T4 | quiescence probe for "confirmed" in tests | in-process hook exists (engine_quiescence_probe ctor arg) |
| T7 | independent files | consistent |
| T1 self | tests vs interface | consistent |
| T2 self | crash test needs subprocess using watchdog only | consistent |
| T3 self | "run against HEAD~ of Task 2 to show red" | vague; how to show red-before |
| T4 self | S1-S2 rebuilt from README only (scratch script not in repo) | acceptable |
| T5 self | marker-file detection of in-progress write | consistent |
| T6 self | ok | |
| T7 self | guardrail-6 stop if old test asserts old order | consistent |

Ruling: BudgetWatchdog._write_once stores the snapshot it wrote in self._last_written_snapshot; persist_now() returns it — keeps persist()'s return contract — cost if wrong: small refactor.
Ruling: Task 2 adds BudgetWatchdog._write_record_file(self, snap: dict) -> None (note §3.2 step 4: temp file + replace); Tasks 1-3/5 tests slow THIS method — gives one patch point — cost if wrong: test edits.
Ruling: red-before for T-D4.1/T-D4.2/T-D4.5 is shown by running the new Task-3 test file against a temporary `git worktree add /private/tmp/p1-d4-red 240bc13` (removed after), with the same slowdown applied to `_persist_unmeasured`; record counts in the report — cost if wrong: weaker red evidence only.

## Tasks
Task 1: dispatched (BASE 240bc13, implementer opus, agent a0133c94355dae86a)
Task 1: implementer DONE_WITH_CONCERNS aae7dba (concerns = stat interpretation choices, accepted); review dispatched (opus)
Task 1 review: Approved, 0 Critical/Important; 5 Minor. Ruling: fix Minor 1 (stop vs dead), 2 (thread death outside write_once), 4 (timing bounds) now — researcher wants no rework — cost: one small round. Minor 3 (shared exception re-raise) parked: harmless. Minor 5 (writer_dead once per run) accepted as the run-timings meaning.
Carry to Task 2: write_once must never call write_now re-entrantly from the writer thread nor take _write_lock; drain_writer_stats before stop.
Task 1: fix round 1 a52ffe8 (Minor 1,2,4); scoped re-review dispatched
Task 2: dispatched (BASE a52ffe8, implementer opus, agent a46c0bc16456f6e1c)
Task 1 re-review: Approved. Parked for the final fix wave: (a) make _describe robust (an exception whose __str__ raises could leave a write_now waiting 30 s — loud, but avoidable); (b) add a test reaching _run's outer except (clock raising on its 2nd call in the writer thread). Ruling: park — Task 2 is running and does not touch budget_writer.py — cost: one small commit later.
Task 1: complete (commits 240bc13..a52ffe8, review clean, 2 minors parked)
Task 2: implementer DONE 4996899 (concerns 1-4 accepted: memory updates under lock; persist_now refuses under watchdog lock; dispatch/await cap check without file merge — launcher lock excludes a second process; weakref writer). Separate writer review (Tasks 1-2) dispatched
Writer review (Tasks 1-2): Approved, 0 Critical, 2 Important, 5 Minor.
Ruling I1: persist_now waits (sliced) while the writer is alive and a write is in flight; timeout only when nothing is in flight — signed note §3.3/§7 says a stalled FS blocks the sync write — cost if wrong: a stop path can wait on a hung mount (as today).
Ruling I2: cache the resolved campaign_dir key at watchdog init; request path does no realpath — R-D4.1 — cost: none.
Ruling: fix M1, M2 (under-count risk), M4, M5, and parked P1, P2 in the same round; M3 (v1 call_count now counts writes) goes to the Task 6 brief.
Task 2: fix round 1 dispatched to implementer a46c0bc16456f6e1c
Task 2: fix round 1 c23442b + b1f0b03 (campaign flag clears under lock); scoped re-review dispatched
Task 2 re-review: Approved. Parked for final wave: nvidia_runtime.py:8214-8222 test-shim clock reset not under the watchdog lock (same M2 pattern). Noted: M4 close-vs-request race window (outside lifecycle; no fix).
Task 2: complete (commits a52ffe8..b1f0b03, review clean, 1 minor parked)
Carry to Task 3: tracer must also wrap os.stat/os.lstat/os.path.realpath (metadata I/O, writer review I2). Carry to Task 6: v1 call_count/calls now count writes, not persist() calls (writer review M3).
Task 3: dispatched (BASE b1f0b03, opus, agent ae8ddbac367d2ce01)
Task 3: implementer DONE_WITH_CONCERNS 976f378. Red at 240bc13: late 87-108/110, p99 1.8-8.2 s, 532 blocking calls, closed loop 4.7 vs 291 req/s. Green at HEAD: 0 late, p99 0.02-0.53 ms (11/12), one 1.126 ms (jitter, no write overlap).
Ruling: T-D4.1 keeps signed p99<1 ms on Linux (T9); macOS uses the signed pacing test's 2 ms bound plus a causal assertion on every platform (no send with lag >=1 ms overlaps a writer write) — the D4 claim is causal; Mac jitter is not D4 — cost if wrong: reviewer may want 1 ms on Mac too (report it).
Ruling: T-D4.5 longer/paired runs, threshold 5 % unchanged.
Finding for the reviewer (no code change): note §2.2 O2 "short FIXED_LENGTH" — request loop continues, but the run ends FAILED ADMISSION_TRACE_INVALID (FIXED_LENGTH_SHORTFALL) at the admission join; and a real not-sent O3 ends FAILED ADMISSION_TRACE_INVALID (MISSING_REQUEST_EVENTS). R-D4.1 on the path holds; only the table's final-status column is inaccurate.
Ruling: T-D4.1 on macOS asserts only late_at_gate==0 + causal no-write-overlap; p99 logged not asserted (one 8.43 ms OS stall after the gate seen, no write overlap); Linux keeps p99<1 ms (signed) — cost if wrong: reviewer may want a Mac bound; the signed pacing test still bounds Mac lag at 2 ms.
Task 3: implementer DONE 976f378..04f04fa; review dispatched (sonnet)
Task 3 review: Approved; I1 positive control + M1 (more tracer targets) + M2 (pin comment) sent to implementer; M3 noted.
Ruling: the overlap check was flawed (writes cover ~10 % of a run, chance overlaps; RHO040 seed11 req 66, 1.172 ms inside a write). Replaced by a blocked-send signature: lag >= 20 ms AND send within 5 ms after a write's end that began before the scheduled send. Self-tested on synthetic cases — cost if wrong: a slower-than-signature block could escape; T9 on Linux keeps p99<1 ms as the backstop.
Task 3: fixes ccdba9e (I1,M1,M2) + 23180bf (signature check). Concern (new check not run on 240bc13) accepted: red-before already shown by late_at_gate/p99 there; checker self-tested. Scoped re-review dispatched (sonnet).
Task 4: dispatched (BASE 23180bf, opus, agent a6fbf354d4d3a741a) while Task 3 re-review runs (read-only)
Task 3 re-review: Needs fixes (1 Important): non-vacuity of the signature check (assert >=1 send with due inside a write per run). Also fix: tracer self-test filtered to the current thread (flake risk from lingering writer threads); blank lines. Minor (back-to-back writes blind spot) noted.
Ruling: queue these test-only fixes right after Task 4 (Task 4 implementer is committing on the same branch; avoid concurrent commits) — cost: Task 3 completes later.
Task 4: implementer DONE_WITH_CONCERNS 7665c70 (new LOCAL_RUN_PARTIAL_REASONS set; abort at detection; quarantine I/O under a module lock not the watchdog lock; confirmed_stop_id in artifact; S1/S2 in subprocesses; production stop-owned branch not exercised). Separate O4 review dispatched (opus).
Task 3: fix d83f904 (non-vacuity assert, self-test thread filter, blank lines). Ruling: tiny test-only diff, verified by its 6/6 run; covered by the final whole-branch review instead of a separate re-review — cost: a defect here surfaces only at the final review.
Task 3: complete (commits b1f0b03..d83f904 excluding Task 4's 7665c70; review clean after fixes)
Task 4 separate O4 review: Approved; I1 (pre-existing): production cleanup deadline 50 ms (cancel_grace_s None) vs stop-owned 0.5-1 s, so production O4 nearly always ends CLIENT_TIMEOUT_UNCONFIRMED and the campaign stops (fail-closed). Ruling: no code change (behaviour change needs the reviewer; Methods sentence covers "or the unconfirmed variant"); report to researcher/reviewer as a finding with the option to give the O4 stop-owned step a realistic bound.
Fix round dispatched: M2 (probe sleeps, negative control), M3 (S2 step 5 pinned), M4 (pin LOCAL_RUN_PARTIAL_REASONS; breaker count), M5 (second unconfirmed timeout overrides kind). M1 (quarantine-after-clear, fail-closed, needs two concurrent stops) noted.
Task 4 fix round 1: 12f011d (M2 with negative control red 2/2, M3, M4, M5 + BUDGET_DURING_AWAIT override + campaign guard).
New defect found (pre-existing, newly exposed): SendAbortedError at the send gate escapes execute_run on any abort -> collect fails, ledger COLLECTING, run STARTED.
Ruling: catch at the worker; observation cancelled, request_sent False, no send stamp; counted cancelled (attempted already counted); send_pacing.aborted_at_gate; run ends with its original abort reason — invariant attempted = completed + cancelled + timed_out kept; PARTIAL runs are never kept — cost if wrong: a count convention in PARTIAL runs only.
Task 4 fix round 2: fbdb34e (gate-abort fix both shapes; production stream backend used to give a never-sent request a fake send stamp — fixed; M5 guard test). Concern: signed pacing test failed once under load (passed 3/3 alone) — watch at the gate run. Scoped re-review dispatched (sonnet).
Task 4 re-review (12f011d..fbdb34e): Approved, 0 Crit/Imp. Round 3 (last) dispatched for Minor 1 (reverse-order M5 loses first stop id — R18, crash window) and Minor 2 (transient UnconfirmedStopError relabelled BUDGET). Minor 3-5 noted (budget-at-gate undercount of aborted_at_gate; interrupt artifact lacks gate-aborted; pacing flake).
Task 4 round 3: d49369f (first stop id kept on confirmed-after-unconfirmed; transient UnconfirmedStopError during an abort not a budget stop). Fix cap reached (3/3). Ruling: round-3 diff covered by the final whole-branch review; open edge case (another worker's budget cleanup confirming later -> run unconfirmed, watchdog confirmed) fails closed — parked and reported to researcher/reviewer.
Task 4: complete (commits 23180bf..d49369f, 3 fix rounds, 1 edge case parked; production I1 50 ms grace reported)
Task 5: dispatched (BASE d49369f, sonnet, agent ab519675c7e527bcf)
Task 5: implementer DONE_WITH_CONCERNS 44473e5 (_close_watchdogs with sync_clock in qualify/estimate/collect finally). Existing test test_collect_marks_the_run_in_progress_partial_with_signal_terminated flaky at d49369f (4/6 fail, missing failure-artifact.json) — bisect dispatched; Task 5 review dispatched.
Task 5 review: Approved; fix round dispatched for Minor 1 (close even if sync_clock raises), 4 (runner/backend init), 2 (case B proof). Minor 3 noted; Minor 5 = flaky test, bisect running.
Task 5: fix 3ce1cec (close always runs; runner/backend init; case B proof). Covered by final review. Task 5: complete (commits d49369f..3ce1cec, review clean)
REGRESSION (bisect): test_collect_marks_the_run_in_progress_partial_with_signal_terminated — 240bc13 0/8, a52ffe8 0/8, 4996899 5/8 (first bad), c23442b 4/8, b1f0b03 4/8, 7665c70 8/8, d49369f 7/8. Cause: pre-existing race now won by the worker — SIGTERM: main thread's interrupt path vs the worker's inner run_with_timeout cancel → BudgetExceededError → partial-observations.json (BUDGET_CEILING_EXCEEDED) → _ensure_failure_artifact skips (nvidia_campaign.py:1285) → no failure-artifact.json; interrupt_active_worker waits on the innermost token (_active_worker overwritten, nvidia_runtime.py:1913/2178).
Ruling: fix after Task 6 commits (avoid concurrent commits): (1) interrupt waits for the run's outermost worker deterministically (stack, cancel all, wait outermost); (2) a request cancelled by an interrupt is recorded as interrupted (signal reason), never BUDGET_CEILING_EXCEEDED; (3) a signal-ended run always gets failure-artifact SIGNAL_TERMINATED even if a partial exists (partial kept). Tests: the flaky test 20/20; a deterministic worker-wins test; rare second mode (resume third run FAILED) checked.
Task 6: implementer DONE e5cbbef (N7 v2 key record_writes_per_request; report budget_record info-only; addendum line). Review dispatched (sonnet). Regression fix dispatched (opus) at BASE e5cbbef.
Task 6 review: Approved. Parked for final wave: symlink/regular-file guard in measurement_report_v4 _budget_record (~:441), consistent with _gaps; N7 v2 key names persist_ms_* describe writes (doc only).
Task 6: complete (commits 3ce1cec..e5cbbef, review clean, 1 minor parked)
Regression fix: 4505730 (outermost-worker stack; interrupt cancel never budget; signal-ended run always has failure artifact; extra: new run_with_timeout after interrupt raises). Flaky 0/20 after (15/20, 47/60 before). Review dispatched (opus). Task 7 dispatched (sonnet) at BASE 4505730.
Regression fix review: Approved (rulings 1-3 done; concern a approved; c confirmed). Final-wave items: M1 refusal check + push atomic under _active_workers_lock; M5 stack removal in try/finally on the timeout branch; concern b extend ruling 3 to INTERRUPTED_DURING_COLLECTION (Ruling: yes — same evidence argument; cost: none); M2 never-sent requests on the interrupt path recorded aborted (request_sent False, aborted_at_interrupt); M3 pacing wait also watches the pending interrupt; M4 tests (2+ concurrent in-flight + interrupt; refused-request accounting; campaign-level INTERRUPTED_DURING_COLLECTION).
Task 7: implementer DONE_WITH_CONCERNS 3170062. Checked: stash list empty, tree clean. test_rental1_measurement_report_unchanged fails since Task 6: only difference is the new per-run budget_record (verified by script).
Ruling: add "budget_record" to that test's strip filter, like C2's send_to_queued (signed D4 §7 adds it as information) — not an expected-value change; rental-1 values identical — cost if wrong: reviewer may prefer a separate assertion.
Expected: estimate scenario setup PREFLIGHT_RELEASE_DIGEST_MISMATCH until the release re-cut (needs researcher approval).
Task 7 review dispatched (sonnet).
Task 7 review: Approved. Final-wave minors: fill share_time_at_k when ratio-low + NeverAtK; test evidence-beats-failing-replay; exact-value share test; module docstring line ~21.
Task 7: complete (commits 4505730..3170062, review clean)
Final whole-branch review dispatched (opus), base 240bc13, head 3170062.
Final review: Ready with fixes (0 Critical, 4 Important, 5 Minor). Single fix wave = Must-fix 1-9 + rental-1 strip (earlier ruling).
Ruling: T-D4.5 runs interleaved (base, slowed, base, slowed; medians) — test design, not a campaign measurement; threshold 5 % unchanged — cost: none.
Ruling: emit send_pacing.aborted_at_gate only in aborted results, so COMPLETE bundles stay schema-identical — cost: none.
Ruling: evidence-shape changes recorded in a Category A record under docs/decisions/ for the researcher's acknowledgement before the re-cut (no signature needed; acknowledgement asked).
Ruling: NOT patched (need researcher/reviewer): qualification closed-loop TraceTailStop file I/O under next_idx_lock (pre-existing, Important 4); production O4 50 ms grace.
Final fix wave dispatched (opus, agent a1198aec3cb3e4961, FIX_BASE 3170062)
Final fix wave: be1a906 15d7e9d 8d28d36 d9e510d; 246 passed in the listed suites; SIGNAL_TERMINATED test 10/10. Scoped re-review dispatched.
