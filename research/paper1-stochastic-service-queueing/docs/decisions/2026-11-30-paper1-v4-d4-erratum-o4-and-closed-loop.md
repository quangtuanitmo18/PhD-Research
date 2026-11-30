# Paper 1, campaign v4: erratum to the signed D4 note — production O4, and the closed-loop clause of R-D4.1. Record

**Status.**
- This is an erratum record. It amends nothing silently: the signed note `docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md` (signed 2026-11-29) is not edited.
- Reviewer rulings R1 and R2 of 2026-11-30, relayed by the researcher in chat. The researcher's acknowledgement is asked together with the evidence-shape record.
- R1 is a correction of fact; it needs no signature.
- R2 is Category A: it implements the signed R-D4.1 and changes no estimator, split, threshold or source digest.

## 1. R1 — what a production O4 does (correction of §2.3, X1)

**What the signed note §2.3 (X1) says.** After a confirmed O4, "the harness runs the L4 checks … If they pass, it continues with the next run".

**This holds only when the stop is confirmed inside the cleanup deadline.**
- In production `cancel_grace_s` is not set, so the O4 cleanup deadline is **50 ms** (`src/paper1/nvidia_runtime.py`, the O4 block; read).
- Stopping the run's own vLLM server by stop-owned takes 0.5–1 s.
- So a production O4 is never confirmed in time. It ends **`CLIENT_TIMEOUT_UNCONFIRMED`**, and **the campaign stops** (fail-closed) until `resolve-unconfirmed-stop` (U-note U1–U7).
- The confirmed branch, `CLIENT_TIMEOUT_CONFIRMED_STOP` with L4 continuing, is reachable only with a longer deadline (tests set it in process).

**Decision (reviewer, 2026-11-30): keep this behaviour; no code change.**
- An on-server timeout of 300 s at the designed loads signals a wrong capacity or a hung engine.
- Continuing under L4 could destroy up to three FINAL runs, which L5 does not allow to be rerun.
- Waiting for the operator costs the same rental time as running broken runs, but loses no seed.

**For the operator (operator addendum §11.6).** On `CLIENT_TIMEOUT_UNCONFIRMED`:
- do not resume;
- report to the reviewer with λ / μ̂(16), the queue (admission) trace and the timed-out request's timings.

**Sentence for the Methods notes** (replaces the X1 sentence where it implies continuation). A run in which a request times out at the client (300 s) while still on the server is excluded as PARTIAL. In production the stop cannot be confirmed within the 50 ms cleanup deadline, so such a run ends `CLIENT_TIMEOUT_UNCONFIRMED` and the campaign stops until the stop is resolved by the operator. The analysis's rule of at most 1 % censored requests per run is therefore never reached through this outcome. The B3 review puts P(T > 300 s) at ρ = 0.92 at about 1e-13.

## 2. R2 — the closed-loop clause of R-D4.1 (correction of §1.3)

**The omission.** Note §1.3 traced the open-loop request path and the per-request persist. It missed one blocking call on the **qualification closed loop**.
- Before each slot claims its next attempt, the runner calls the stop predicate while holding `next_idx_lock`.
- That predicate is `TraceTailStop.__call__` (`src/paper1/nvidia_capacity_qualification.py:215-250`). It opens and reads the admission-trace segment on the campaign volume.
- So file I/O sits under a lock every slot waits on, between a completion and the next send. R-D4.1 forbids exactly that ("for the closed loop, from a slot's completion to its next send").

**The fix (Category A, this cut).**
- A poller thread reads the trace segment at a bounded interval.
- The predicate on the slot-claim path reads memory only.
- The stop is then late by at most that interval: a few extra attempts. μ̂(16) is still computed from the full trace after the run, so the estimate is unchanged in definition.
- The interval and the measured tests are recorded in the implementation evidence (`docs/evidence/d4-implementation-2026-11-30/`).

**Tests.**
- The T-D4.2 guard extended to the qualification closed loop, red before and green after.
- The closed-loop ceiling of the qualification runner with the trace read slowed to 100 ms is within 5 % of the unslowed run.

**R3 sweep.** Every production path with a send is checked by running the extended guard, not by reading:
- collect open loop;
- collect closed loop;
- qualification closed loop;
- check probe;
- DEADLINE-CAL;
- warm-up;
- rehearsal.

The result is recorded in the same evidence folder and reported before any push.
