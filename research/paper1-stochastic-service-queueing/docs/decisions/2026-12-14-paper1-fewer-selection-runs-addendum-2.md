# Paper 1 second addendum of 2026-12-14 to the FEWER_SELECTION_RUNS record: a lost run that the replacement rule does not cover

- **Status:** SIGNED by the researcher on 2026-12-14 (text as given in the reviewer's ruling on item 57, unchanged). Category B (it widens the scope of a signed record).
- **Completes:** the signed record `2026-12-09-paper1-fewer-selection-runs-record.md` §1.1 and its G2 addendum `2026-12-09-paper1-fewer-selection-runs-g2-addendum.md`. Neither file is edited.
- **Why:** §1.1 lists three causes, and all three follow a replacement that was due. A run can also be lost for a reason that record 1 §6.1 (a) does not replace. Known case (reviewer ruling of 2026-12-11, item 50): in the v4 harness a measured request that reaches the 300 s limit ends the run as an unconfirmed stop (PARTIAL, `BUDGET_CEILING_EXCEEDED` with `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`), not as `CLIENT_TIMEOUT_CONFIRMED_STOP`, so no replacement is due. Under §1.3 the DEV fit refuses such a campaign today.

## 1. Scope added

1. §1.1 gains a fourth cause: an OPEN-DEV SELECTION run of main7b that is not COMPLETE, has no rerun still due under run-limits L5, and is not replaceable under record 1 §6.1 (a) (its loss reason is not `CLIENT_TIMEOUT_CONFIRMED_STOP`).
2. The loss reason is read from the campaign ledger. It is never typed.
3. §1.2 (each load keeps at least 2 runs, each seed at least 2 loads) and §1.3 are unchanged.

## 2. Rules

1. §2 (rules on the runs present) and §3 (flag) of the record apply unchanged. For each lost run the flag lists the run id, its ledger status, its stop reason and, when present, its unconfirmed-stop reason.
2. §2 and §3 of the G2 addendum apply to such a run: G2 is computed on the runs present, and the lost run's partial admission trace is reported, descriptive only.
3. No run is replaced or rerun under this addendum.

## 3. What this addendum does not change

The replacement rule of record 1 §6.1 (a); run-limits L4, L5 and L9; every threshold and band; TRAIN and FINAL analyses.

## Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-14 | text given in the ruling on item 57 |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-14 | "Nhà nghiên cứu ký phụ lục thứ hai 2026-12-14 của biên bản FEWER_SELECTION_RUNS, đúng văn bản ở trên." (relayed in chat) |
