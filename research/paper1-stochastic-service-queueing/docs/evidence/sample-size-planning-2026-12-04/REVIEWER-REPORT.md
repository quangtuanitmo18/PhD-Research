# Report for the reviewer: sample-size draft, revision 4 (2026-12-04)

**Verdict.** Revision 4 writes your ruling on revision 3 into the draft as a new §6D, and adds the separate b4 record `docs/decisions/2026-12-04-paper1-crps-b4-record.md` (DRAFT, Category B). Nothing is signed and no code was changed.

Revision 3's sections stay, read through §6D, except two that are now superseded in place:
- the stage balance checks (§6A.6, §7);
- the G5-on-a-new-host rows (§6A.1, §6A.5).

Commits so far:
- rev 1 `78705fd`; rev 2 `68bc7e2`; rev 3 `3fc7548`, `60abf39`, `8512e86`;
- rev 4 `616690c`, plus the commit that adds this report.

## Your items and where they are written

| Item | Draft | Evidence | Result |
|---|---|---|---|
| 1 (e) stays | 6D.1 | — | written |
| 2a MF receipt binds the sealed-final inventory digest | 6D.2 a | — | written as MUST |
| 2b FINAL statistics in collect / status / logs | 6D.2 b | `outputs/final-stat-leak-check.md` | `collect` prints nothing per run. `status`, `verify`, `export` and `verify-copy` print state and counts only. **One leak:** the failure script `c11-error.sh` pastes 80 vLLM log lines, including tokens/s and KV usage. Silenced by a filter (script only). |
| 2c G5 on the same pod only; dependency on b4 | 6D.2 c | — | written. Without b4, G5 cannot be known in time (91 h against about 70 h), so H2 would be not tested. The extra OPEN-DEV SELECTION run takes about 6.3 h; cap 8.2 h ≈ 18 USD. |
| 3 §6A.9 accepted | 6D.3 | — | written |
| 4 b4 separate record | 6D.4, b4 record | `crps-b4/VALIDATION-R4.md` | drafted; validation below |
| 5 G3 root cause by test, fix, report check, T9, category | 6D.5 | `g3-receipt/` | **root cause found by test**; fix F1 + F3 is **Category A** (reason below) |
| 6 G4, G5; G2 and G8 out; G6 documented | 6D.6 | — | written |
| 7 safety copies ≤ 12 h | 6D.7 | `outputs/safety-copy-design.md` | per-run spool written by collect. Data held only on the pod: at most about 4 h. Cost about 0.1 USD of pod time. |
| 8 PB2 rule replaced | 6D.8 | — | recorded as your rule change, with your reason; rules a–f; lowest priority |
| 9 one balance rule | 6D.9, 6A.6, 7 | — | stage checks struck; alert below 60 USD, floor action at or below 33 USD; verdicts from a host change marked under S7; auto-pay; what happens if the Mac sleeps |
| 10 erratum | 6D.10 | — | asked once in chat; not written for the researcher |
| 11 ordered code list | 6D.11 | — | 18 items, each with category, record and whether it blocks the image |

## Findings you have not seen yet

1. **G3 root cause, found by test.**
   - **Cause.** vLLM 0.25.0 stops the engine with `mode=abort timeout=0s` and force-kills EngineCore before the patch's `Scheduler.shutdown` hook runs. So `collector.close()` never commits, and the start-up receipt stays. It is not the harness's SIGKILL.
   - **Evidence.** All 89 real-vLLM sessions on disk are unsealed. The emulated force kill reproduces the pilot receipts in 10 of 10 runs; a clean close gives `COMPLETE` in 20 of 20.
   - **Why T9 never caught it.** The single-process T3 fake server hides the defect. T9 must therefore use a split fake server (F4) to show sealed receipts, and the first real server stop at qualify is the real check.
   - **Category A.** F1 (seal from the file after stop) and F3 (a visible check plus the segment-equals-slice check) restore the anchor the signed spec requires: "its receipt SHA-256 covers that file", spec `:520-522`. They change no estimator and no value.
   - **F2** (a vLLM shutdown timeout) is optional. It touches the signed serving flags, so it needs your approval.
2. **The current CRPS routine misses its stated cap on weibull.**
   - Against an exact closed form it is off by +2.1 × 10⁻⁸ s at k = 1.2. That is above the 1e-8 s selection cap, while the routine reports 2.5 × 10⁻⁹ s and raises nothing.
   - At the fitted shape the error is 3.7 × 10⁻⁹ s, 3× its own estimate.
   - b4 is within 10⁻¹⁶ s of the exact value, and brute force sides with b4 on 60 of 60 rows across all four families.
   - The error cannot change a ranking. But if b4 is not signed, the defect stays in the frozen chain and needs its own record or a stated limitation.
3. **v1 contract caveat.** The 91 h freeze projection and the 100-row b4 timing both used the v1 `AnalysisContract()`. A v4-contract timing is open work in the b4 record.
4. **End-of-rental conflict in the balance rule (6D.9).**
   - Your §6C plan ends at about 9 USD. It crosses the 33 USD floor action at about 108 h, so the rule would stop the campaign about 12 h early. Switching auto-pay off "when the remaining cost is below the balance" does the same.
   - **(A) Recommended:** keep the levels fixed, make the last top-up 53 USD, and switch auto-pay off only when the balance is at least the remaining cost plus 33 USD. The rental then ends with about 26–33 USD of credit.
   - **(B)** Taper the levels over the last day.
5. **Safety copies reverse ADD §7 / R15** ("no mid-way copy"). Your item 7 is taken as that re-ruling. Three points are yours (6D.7):
   - the rule when a spool write fails. Proposed: carry on with an alarm, and apply the floor action if nothing has been pulled for 12 h;
   - pulls during a measured window. Proposed: allowed with a bandwidth limit, then tested once on the pod with a dispatch-lag check;
   - the spool as evidence if the pod is lost. This needs a `verify-spool` command.

## The b4 record in brief

On synthetic rows at M = 1 024:
- b4 agrees with brute force on all four families (within 2.7e-15 s) and is deterministic across processes and pool orders.
- With the round-off term it bounds its own error on all 28 edge cases.
- It covers every multi-component online mixture of v4, including the `_rho` and `_q` families. One-component and FIXED_LENGTH cases stay with the current routine's closed form.
- Small shapes (k = 1.2, 2, 4) pass, at 0.06–0.29 s per row.

Still open before adoption: a v4-contract timing, shapes below k = 1.2, the gamma large-y term (y ≳ 3.6 × 10⁴ s), and the tests of its §7. Adoption only if the record is signed before the analysis code hash is frozen (before S11).

## Verified by the main session (not only by subagents)

- Pilot-2 vLLM logs: the shutdown sequence, in 75 of 76 logs.
- The b4 closed-form check, re-run with identical output.
- The original b4 file hashes, unchanged.
- The `status` and `c11-error.sh` lines.
- The export refusal lines.
- Mac free space: 86 GiB.

## Not verified

- On a pod: whether vLLM 0.25.0 has a shutdown-timeout option, and whether "force killing" means SIGKILL. One stop with debug logging settles both, and it can ride qualify.
- The rsync server's argv against the L4 scan, and a pull's effect on dispatch lag.
- b4 below k = 1.2, on real rows, and its timing under the v4 contract.
- None of the code in 6D.11 exists. No tests were run, because no code changed.
