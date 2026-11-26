# Paper 1, campaign v4: the scope of a signed budget (B1–B5). Note for signing

Status: **SIGNED 2026-11-23**: B1–B4, and B5 = (a). The researcher signed in chat ("Ký B1–B4, B5 (a)
— Nguyen Quang Tuan (quangtuanitmo18), 2026-11-23"), with one addition to B1 made before signing (the
sign helper prints the campaign's cumulative cost). Signer: Nguyen Quang Tuan (quangtuanitmo18).

- The signed text is this file at the commit that records the signature; its SHA-256 is in that
  commit message. Any later change is an appended amendment.
- Found by the T9 rerun on image 2f (`docs/evidence/t9-rerun-2026-11-23/`, finding D1) and the review
  of 2026-11-23.

## The question and the answer (from code and the T9 run, no change)

**Question.** Is `cumulative_elapsed_seconds` carried across scopes (qualify → estimate → main) within
one campaign?

**Answer: yes.** Each cap is compared with the campaign's whole cumulative time and cost, not with the
time spent under that cap's own authorization.

- **Code** (inferred from reading):
  - There is one `manifest/budget-usage.json` per campaign directory (`BudgetWatchdog.usage_path`,
    `src/paper1/nvidia_runtime.py:981`).
  - Every watchdog, whatever its authorization, starts from
    `max(usage.cumulative_elapsed_seconds, ledger.budget_usage.cumulative_elapsed_seconds)`
    (`_load_persisted_elapsed_seconds`, `nvidia_runtime.py:1120-1311`). The authorization hash in the
    file is checked only for its format; it never resets the count.
  - The cap check is `cumulative_elapsed_seconds >= max_seconds`, and likewise for USD through
    `max_affordable_seconds` (`nvidia_runtime.py:1447-1463`). `max_seconds` is the cap of the current
    authorization.
- **The T9 rerun** (verified by running):
  - At freeze, the pilot campaign held 3369.26 s, all of it from qualify and estimate.
  - The main collect then started from that number. Its failure artifact shows
    `cumulative_elapsed_seconds` 3568.4 against `max_seconds` 86 400 under the main authorization
    `b701d451…`.
  - The rehearsal, which copied the pilot's `manifest/`, refused at once: `ceiling (2700.0s) exceeded … elapsed=3369.258s`
    (`rehearsal-budget-usage.json`).
- **Tests.** No test pins the scope either way. `test_warmup_clock_contract.py::test_epoch_invariance_with_prior_campaign_usage`
  uses prior usage only to check that the dispatch schedule does not depend on the clock origin.

**Consequences on the A100** (inferred, from the guide's numbers):

1. **The estimate cap counts qualify's time.** The estimate authorization (14 400 s / 10 USD) starts
   with qualify's consumption already counted. A 1.5–2 h qualify leaves estimate 2–2.5 h and about
   5–6 USD, not 4 h and 10 USD. Estimate can be cut by its cap for a reason unrelated to estimate.
2. **The collect cap counts all calibration.** The pilot's collect cap of 86 400 s / 55 USD (D4b)
   starts after qualify and estimate. The pre-C9 check uses the full 60 480 s and 38.5 USD, so it
   **overstates** what collect has left.
3. **The rehearsal can never run** after a real calibration (D1). Its 2700 s / 2 USD cap is
   `min(signed, rehearsal)` and is compared with the pilot's cumulative time, which it copied.
4. **No rental-wide cap is enforced in code.** `PAPER1_MAX_RENTAL_USD` and
   `PAPER1_MAX_RENTAL_SECONDS` exist in `session.env` (`:101-102`), but nothing in `src/` reads them.
   So the cumulative count is today the only thing close to a rental-wide limit, and only by accident.

Points 1 and 2 bias nothing in the data, but they cut runs or misstate the remaining budget. Point 3
blocks the guide's go/no-go step (C8R).

## The change (for signature)

- **B1. Each authorization's cap counts only the time and cost spent under that authorization.**
  - `budget-usage.json` gets a per-authorization block, keyed by `authorization_sha256`, with that
    authorization's elapsed seconds, billed seconds and estimated USD.
  - The cap check uses that block.
  - The campaign-wide cumulative numbers are still recorded unchanged (`cumulative_*`), and reports
    show both.
  - A file written before this change has no per-authorization block. It is read as "all of the
    cumulative belongs to the authorization it names", which is today's behaviour, so nothing old
    changes meaning.
  - **Every new authorization gets a fresh cap.** For example, a qualify that fails and is signed
    again gets another 7200 s.
  - So the signing helper (`p1_sign_auth` / `p1_sign_approvals`) **prints the campaign's cumulative
    elapsed seconds and estimated USD so far**, from `budget-usage.json`, at the moment of signing.
    The signer always sees the total already spent before granting more. (Added before signature,
    review of 2026-11-23.)
- **B2. A rehearsal starts with a fresh budget.** `init --rehearsal --from-frozen` does not copy
  `manifest/budget-usage.json`, and it writes the rehearsal ledger with an empty `budget_usage`.
  - The pilot's two files are copied to `manifest/pilot-provenance/` as read-only provenance, which
    no watchdog reads.
  - The rehearsal cap stays `min(signed, 2700 s / 2 USD)`, counted from zero.
  - The pilot directory is unchanged; the existing hash test stays.
- **B3. Resume within one authorization stays cumulative**, as today.
  - A run stopped by its cap resumes nothing under the same authorization (cap-stop semantics and
    U7 unchanged). A new authorization is a new signature.
  - The D1 boot-id rule and the unconfirmed-stop resolution (U1–U7) are unchanged.
- **B4. The pre-C9 check uses the collect authorization's remaining budget**: its cap minus what
  has run under it. Before the first collect, that is the full 86 400 s / 55 USD.
  - The guide's text and formula change accordingly.
  - The rental-day sheet also records the campaign-wide cumulative cost at C9, so the rental total
    stays visible.
- **B5 (open question, not proposed for signature yet). An enforced rental-wide cap.** With B1, no
  number bounds the whole rental. Options:
  - (a) Accept it: each stage is bounded by its signed cap, and the sum of the signed caps (5 + 10 +
    55 USD, plus the rehearsal's 2) is the bound.
  - (b) Enforce `PAPER1_MAX_RENTAL_USD`, set at C4 from the approved rental budget, as an extra stop
    on the cumulative.

  The researcher decides. (a) needs no code; (b) needs a value approved per rental.

  **Decision: (a)** (2026-11-23).
  - The signed caps sum to 5 + 10 + 55 + 2 = 72 USD, below the rental's 85 USD ceiling.
  - Pod idle time (reading the go/no-go, copying data) is watched by the researcher, as agreed.
  - No code.

## Not changed

- Measurements, estimators, thresholds, schedules and data.
- The cap values themselves (7200 s / 5 USD, 14 400 s / 10 USD, 86 400 s / 55 USD, 2700 s / 2 USD).
- The watchdog's phase ceilings, stop paths and grace.
- The cumulative campaign record.

## Tests (after signature)

1. Qualify, then estimate in one campaign: estimate is refused only when its own time reaches
   14 400 s. A prior qualify of 7000 s no longer counts against it.
2. Main collect after calibration: its cap is not pre-consumed. The campaign cumulative still
   includes calibration.
3. Rehearsal after a calibrated pilot: collect runs, and the cap counts from zero. Pilot hashes are
   unchanged, and the provenance copy is present and unread.
4. Resume under the same authorization: still cumulative. A cap-stop, followed by a resume, makes
   no progress.
5. A pre-change `budget-usage.json` without the per-authorization block keeps today's behaviour.
6. The T9 chain reaches the rehearsal's collect after a real-length calibration.

## Signature

- [x] B1 (with the cumulative-cost print at signing)   - [x] B2   - [x] B3   - [x] B4   - B5: **(a)**

Signed by: Nguyen Quang Tuan (quangtuanitmo18) Date: 2026-11-23 (in chat: "Ký B1–B4, B5 (a)")
