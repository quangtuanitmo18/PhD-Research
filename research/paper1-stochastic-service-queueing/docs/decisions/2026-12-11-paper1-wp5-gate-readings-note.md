# Paper 1 note of 2026-12-11: WP5 gate readings for `wp5-attest`

- **Status:** SIGNED by the researcher on 2026-12-11 (version `4241ec5` with the "Known property" paragraph added in §3 point 2.7 as the reviewer required). Category B (it reads a signed record where that record gives no mechanical criterion).
- **Reads, does not edit:** the signed WP5 record `2026-11-11-paper1-wp5-q1-state-contract.md` (gate table §3, thresholds, decision rule §4). The record file is not changed.
- **Source:** reviewer ruling of 2026-12-11 on the controller's gate table (`docs/plans/2026-12-11-paper1-wp5-attest-gate-table-plan.md` on the code branch), relayed by the researcher in chat.
- **Scope:** how `wp5-attest` computes the files G1, G3-dry-run, G4, G6 and G7 that `analysis.preregistered.wp5_gates` reads. Every file is computed by code from named inputs; a missing input refuses; no outcome is typed. G4, G7 and G1 (d) are mechanical in the record itself; the other readings take effect with this note's signature.

## 1. G1 — telemetry qualified

1. **Scope (G1-1).** The G1 attestation of the 7B contract covers every COMPLETE main7b run whose rows enter a 7B fit or gate: the DEV campaign, the top-up campaign and the replacement campaign. PARTIAL runs do not enter the gate; their figures are reported apart, descriptive only.
2. **3B.** The same checks run on the COMPLETE external3b runs (DEV-3B and its top-up) and are written to a separate file that `freeze-3b` reads. If they fail, the 3B M3 is UNSUPPORTED with the reason (same principle as reviewer ruling Q31 (a)); the 7B gate is not affected.
3. **A/B/C (G1-2).** The qualification report of the campaign that holds the runs in scope: DEV, and the top-up and replacement campaigns when they have runs in scope; for 3B, DEV-3B. FINAL's A/B/C is not part of G1.
4. **Checks.** (a) every admission receipt in scope passes the receipt-v2 validator; (b) zero unjoined admission events per run in scope and every running/waiting id joins a request row of that run; (c) the A/B/C block of each report in point 3 passed; (d) zero `CLIENT_ONLY` rows among the rows the winning kernel is fitted on.

## 2. G3 — dry run

1. **G3-1.** The current code stays: the dry-run file is FAIL when any SELECTION run has at least one replication that visits a state outside the support; the file lists each cell and its count. **This is stricter than WP5 §3**, which allows a cell that hits out-of-support to be "excluded from the Q1-state scope before FINAL and recorded as a limitation". Excluding single cells is not implemented, because it needs a new contract field and new handling in FINAL scoring.
2. **G3-2.** The number of replications and the seed rule come from F14 of the queue policy that will be frozen (200), not hard-coded in `wp5-attest`.

## 3. G6 — drift and accounting

1. **G6-1.** Completion count = attempt count in every replication of every run. (A replication's completions cannot exceed its attempts, so the condition on the mean and on every replication are the same.)
2. **G6-2, "growing monotonically" (pass criterion (b)).**
   1. For every SELECTION run present, simulate as the G3 dry run does (same kernel, replications and seeds).
   2. q_i = the number of requests waiting (arrived, not yet in service) just before measurement attempt i arrives, in one replication.
   3. The last half of the window = the attempts whose arrival order is greater than n/2, split into consecutive blocks of 100 attempts (the primary block size of DR-5 §5); an incomplete last block is dropped.
   4. b_k = the mean over replications of the mean of q_i in block k.
   5. A run "grows monotonically" when b_1 < b_2 < … < b_m (strictly increasing for every adjacent pair). A cell fails G6 (b) when at least one of its runs does.
   6. The drift table prints b_k for every run, passing or not.
   7. Known property (reviewer's check of 2026-12-11, a test world with 16 servers, Poisson arrivals, one fixed arrival schedule per run, 200 replications, 2 200 attempts): the rule flagged 0 of 400 runs at rho = 0.92 (three variants: empty start, warm start, exponential service), 1 of 400 at rho = 1.00 and 31 of 400 at rho = 1.05. It is the literal reading of the record and a weak detector of drift. The drift table therefore also prints, for every run, the least-squares slope of b_k against k and the ratio b_m / b_1; both are descriptive and never enter the gate.
3. **G6-3, "measured completion accounting … reproduced in scope".** A reconciliation check, not a comparison of measured with simulated completions. It passes when, for every run: (i) the simulated attempt set equals the run's scheduled measurement attempt set; (ii) measured completed + failed + unresolved = scheduled attempts. Measured failed and unresolved counts are printed; they are handled by DR-5 §1 and do not fail G6.

## 4. G4 — reduction (mechanical in the record)

Run the test id `test_gap8a_k1_serial_and_state_simulators_must_agree_on_campaign_poisson_rho_scenario` on the release commit with the release `.venv`; PASS only if the outcome is `passed` (not xfailed, not skipped); record the node id, the commit, `analysis_code_hash` and the SHA-256 of the pytest log.

## 5. G7 — blocking records (mechanical in the record)

**G7-1.** The implementing commits of Gap 1/6B are `e177dc6` (length model 1-A, 6B-2) and `cb4725b` (TRAIN-only checks); Gap 8B and Gap 7 are implemented at `ced2b22`. The check: the Status lines of the three records (`2026-11-11-paper1-gap8b-measurement-origin-amendment.md`, `2026-11-11-paper1-gap7-deadline-boundary-amendment.md`, `2026-11-09-paper1-gap1-gap6b-methodology-amendment.md`) contain "SIGNED", and `ced2b22`, `e177dc6`, `cb4725b` are ancestors of the release commit.

## 6. What this note does not change

The WP5 thresholds, the decision rule, K, the contract schema, `wp5_gates.g3_outcome`, any estimator or split.

## Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (relayed by the researcher in chat) | 2026-12-11 | readings given in the ruling on the gate table; draft `4241ec5` read and accepted with the "Known property" paragraph |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-11 | "Nhà nghiên cứu ký ghi chú \"WP5 gate readings\" 2026-12-11 sau khi đoạn \"Known property\" ở mục 1 được thêm vào." (relayed in chat) |
