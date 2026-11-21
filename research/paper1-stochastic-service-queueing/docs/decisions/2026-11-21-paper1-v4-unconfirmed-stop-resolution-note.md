# Paper 1, campaign v4: a recovery path for an unconfirmed stop (pass 2e). Note for signing

Status: **SIGNED 2026-11-21** — "Ký U1–U7" (researcher, in chat, 2026-11-21, answering the request for
the sentence "Ký U1–U7 — Nguyen Quang Tuan (quangtuanitmo18), 2026-11-21"). Signer: Nguyen Quang Tuan
(quangtuanitmo18). Amended the same day before signing (U2 port source, new U7, U4/U6 adjusted). The
signed text is this file at the commit that records the signature; its SHA-256 is pinned in that commit
message and in the T3 plan. Any later change is an appended amendment.
Found: 2026-11-21, while answering the review's code-reading question after the T8 gate. The answer
is inferred from reading the code, not from a run.

## The problem

1. **The watchdog leaves a flag set.** When the budget cap or a phase timeout fires while a worker is
   inside a long call (warmup, or a stream read with the 300 s inactivity limit), every cleanup step
   is bounded by a grace of at most 0.35 s (`src/paper1/nvidia_runtime.py:1567-1571`). This covers the
   cooperative cancel, `stop_owned` and the join.
   - vLLM's shutdown takes longer than that. The cleanup then times out, or the worker is still alive,
     and the watchdog records `unsafe_unconfirmed_stop = True` (`nvidia_runtime.py:1705-1718`).
   - The launcher lock stays quarantined (`src/paper1/nvidia_campaign.py:882-897`).
   - The process itself exits promptly, because the worker is a daemon thread
     (`nvidia_runtime.py:1514-1517`). The command's `finally` stops the servers
     (`nvidia_commands.py:6871`).
2. **Nothing clears the flag.**
   - `stop-owned` kills the owned processes and removes the lock (`nvidia_runtime.py:2336-2555`), but
     it does not touch the ledger.
   - No other code path resets `unsafe_unconfirmed_stop` in the ledger or in `budget_usage`.
3. **Export refuses for good.** `_verify_campaign_quiescent_for_export`
   (`nvidia_campaign.py:1630-1652`) refuses any campaign whose ledger or `budget_usage` carries the
   flag.
4. **This applies to real campaigns, not only the rehearsal.**
   - If the pilot's collect is cut by its 24 h / 55 USD cap, or a watchdog timeout fires mid-run, the
     pilot's data cannot be exported.
   - Export plus verify-copy is the only path off the pod. The data would be lost with the pod.
   - The rehearsal's 45 min cap makes the case likely on rental day; there, the guide's "INCONCLUSIVE:
     read what ran" path (C8R4–C8R8) fails at export.
5. **The real pilot's collect is not blocked by a rehearsal's unconfirmed stop.**
   - The worker registry lives in process memory and is keyed by campaign directory
     (`nvidia_runtime.py:104-145`); a new process starts with it empty.
   - The quarantine lives in the rehearsal's own ledger and lock.
   - The consumed-authorization scan is per root (`nvidia_campaign.py:1005-1008`,
     `nvidia_evidence.py:254-300`).

Failing closed is right: a campaign that may still have a writer must not be exported. Failing closed
with no recovery path turns an incident into data loss.

## The change (for signature)

- **U1. A new command:** `paper1ctl resolve-unconfirmed-stop --campaign <id> --root <dir> --operator "<name>"`.
  It applies to real and rehearsal v4 campaigns alike. It does not lengthen the grace: that would
  change stop behaviour in every campaign and still guarantee nothing.
- **U2. Preconditions.** All must hold, else the command refuses with a reason code (T11):
  1. No launcher lock (`manifest/launcher.lock.json`) and no stop-in-progress fence: `stop-owned` has
     run.
  2. No live process whose command line references the campaign directory or its owned-process
     registry. This is checked by a scan of `/proc/<pid>/cmdline`, excluding the command itself.
  3. No GPU compute process. This uses the existing probe (`_probe_foreign_gpu_pids` through
     `make_system_probe_runner`, so T3's seam fakes only `nvidia-smi`, as in preflight). It fails
     closed on a probe error.
  4. The campaign's vLLM port is not listening. This uses the existing listening-sockets probe.
     **The port has one source** (amended after review). The signed pilot TOML has no port key, so
     the command resolves the port exactly as the lifecycle manager does:
     - the campaign runtime-config's `port` if present (already refused unless it equals the second
       source);
     - otherwise the lifecycle default.

     Today the default is two literals, `nvidia_runtime.py:2935` (lifecycle) and
     `nvidia_commands.py:614` (`_LIFECYCLE_DEFAULT_PORT`, used by `second_source_values()`). The
     implementation makes them one constant in `nvidia_runtime.py`, imported by `nvidia_commands.py`,
     and the resolve command calls the same port function the lifecycle uses.
  5. The ledger actually carries `unsafe_unconfirmed_stop`. Otherwise the command refuses with
     `NOTHING_TO_RESOLVE`.
- **U3. The record.** The command writes `manifest/unconfirmed-stop-resolution.json`:
  - schema `paper1-nvidia-unconfirmed-stop-resolution-v1`;
  - campaign id, the original `unconfirmed_stop_reason`, and the evidence of each check (process scan
    summary, GPU probe output, socket probe output);
  - the UTC time, the boot id, and the operator string.

  The file is never overwritten; a second resolution refuses.
- **U4. The ledger is appended to, never rewritten.** `unsafe_unconfirmed_stop` stays `true` (in the
  ledger and in `budget_usage`). A new key `unconfirmed_stop_resolved` is added, holding the record's
  relative path and SHA-256. What a resolution allows is set by U5 (export) and U7 (resume).
- **U5. Export accepts a resolved campaign.** `_verify_campaign_quiescent_for_export` accepts the flag
  only when `unconfirmed_stop_resolved` points to a record whose SHA-256 matches and whose checks all
  passed. All other quiescence checks are unchanged (lock, fence, COLLECTING state, in-process
  workers).
  - The record lies inside the campaign tree, so it is in the archive inventory and `SHA256SUMS`, and
    verify-copy carries it.
  - The cut run stays `PARTIAL`; analysis and every measurement are unchanged. The report lists the
    resolution in its `gaps` section.
- **U6. Tests and guide.**
  - Tests: export refused before resolve; resolve refused with a live process that references the
    campaign, with the lock present, with a GPU process, with the port open, and with nothing to
    resolve; export accepted after resolve, with the record in the archive and in verify-copy's
    output; a second resolve refused; both a rehearsal and a real
    v4 campaign.
  - Resume tests, which replace "collect still refused after resolve" (U7): resume refused before
    resolve; after resolve, only not-started runs run, the PARTIAL run is untouched, and a stale or
    tampered record (SHA mismatch) is refused.
  - Guide: a new step after C8R3, for a rehearsal cut by its cap (`stop-owned`, then
    `resolve-unconfirmed-stop`, then C8R4), and the same step in the pilot incident path (C9–C11)
    before C10 export.
  - Then the T8 gate runs again before the image build (this touches `src`).

## Not changed

The grace and every stop path; the watchdog; the cap values; collect's and resume's refusals when there
is no valid resolution; any estimator, threshold or data. The new command reads the machine state and appends one file and one
ledger key.

- **U7. Resume is allowed after a valid resolution** (added after review, 2026-11-21). This applies
  to real and rehearsal campaigns.
  - **Why resume was refused:** a writer may still be live. The resolution's evidence (U2: no process
    references the campaign, no GPU compute process, the port closed) removes that reason. Keeping the
    refusal would then protect nothing and cost a lot: a watchdog cut at hour 5 of a 15 h pilot
    collect would force a new campaign, with qualify, estimate and freeze again (hours of A100), and
    far more on the FINAL rental.
  - **The condition:** the collect/resume quarantine checks (`nvidia_campaign.py:1001-1033`, the
    watchdog's `require_stop_confirmed`, the lock checks) accept the flag only when
    `unconfirmed_stop_resolved` points to a record that exists, whose SHA-256 matches and whose
    checks all passed. Without that, everything refuses as today.
  - **Existing rules still apply unchanged:**
    - only not-started runs run;
    - the cut run stays `PARTIAL` and is listed in the report's `gaps`;
    - the D1 boot-id rule at resume;
    - the cumulative ledger budget. A run stopped by the cap resumes nothing without a new
      authorization, as today; a new authorization is a new signature.
  - The in-process worker check (`_has_active_unconfirmed_workers`) is not relaxed. It is empty in a
    new process anyway.

## Signature

- [x] U1   - [x] U2   - [x] U3   - [x] U4   - [x] U5   - [x] U6   - [x] U7

Signed by: Nguyen Quang Tuan (quangtuanitmo18) Date: 2026-11-21 (in chat: "Ký U1–U7")
