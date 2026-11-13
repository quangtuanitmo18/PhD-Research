# Pre-slice conditional rules and confirmations — 2026-11-12

**Status: SIGNED by the researcher in chat on 2026-11-13 ("Ký tất cả"): items 1–7, 9 and 10 as
written; item 11 resolved as "keep Q2" (see item 11). Item 8 was confirmed on 2026-11-12. The
signature was given before any GPU label existed (the labelling pod had not run; only the stopped
Mac cross-check of 3,452 P1A units exists). Nothing here changes a sealed artefact; every rule below is fixed
BEFORE any GPU label is seen (the labelling pod is planned for 2026-11-13), so that outcomes
cannot steer the slice.** Source: the science-consistency audit of 2026-11-12 (findings S-01 to
S-17, `docs/evidence/pre-slice-audit-2026-11/science-audit.md`), run over
the signed records, the plans and the code at `feature/paper1-slice-tooling` (base `main` 21dac60).

Each item names the record it clarifies, the rule proposed, and why. The researcher signs each
item as written, or writes the alternative beside it. Items 1–7 are conditional rules
(Category B, pre-registered); items 8–10 are confirmations of decisions already taken; item 11
stays open.

## 1. FIXED_LENGTH exact-fit sources may be any P1A text of the split (S-03)

Clarifies `2026-11-10-paper1-real-prompt-workload-amendment.md` item 2 ("OTHER excluded from Paper
A") against plan Task 10 ("cut real text from P1A to exactly L tokens") and
`analysis/workload/fixed_length_run.py` (sources = all P1A prompts of the split, seeded order).
Rule: the OTHER exclusion applies to the family-stratified NATURAL_EOS cells; the FIXED_LENGTH
sources are P1A prompts of the cell's split regardless of label (OTHER and parse-FALLBACK included),
because N is forced and the design (§ "FIXED_LENGTH", 2026-11-09 design) holds that content does
not enter the service-time model at fixed N. Split isolation is unchanged (a source never crosses
splits). Why: the plan text pre-registered "real text from P1A"; filtering to F1–F5 would make
`fixed-length.json` depend on the labels and on the kappa gate for no modelled effect.

## 2. Remedy if the effective-n trigger fires (S-05, S-13)

Clarifies `2026-11-11-paper1-workload-delegated-decisions.md` §4 (trigger: largest single-unit
share of a cell's 64-prefix above 0.25; Category B amendment before the first real `write_slice`).
Rule: (a) the trigger is evaluated on TRAIN / SELECTION / FINAL cells only; WARMUP cells are
reported, never gated (the 4096 WARMUP already shows 21 % in the feasibility report). (b) If a
T/S/F cell fires, the remedy is a per-unit cap on that cell only: at most ceil(0.25 × 64) = 16
prompts of the cell's 64-prefix from one partition unit, the surplus replaced by the next prompts
of the same cell in the pre-registered seeded order; no share, bin or seed changes; the capped
cells and their largest-unit shares before and after are listed in `coverage-report.json` and in
the paper. (c) The cap is implemented in `draw_slice` only after this record is signed and only if
a cell fires; cells that do not fire keep the pure seeded prefix. Why: a cap preserves the
pre-registered order and the B2 shares; merging cells would change the design's cell grid.

## 3. The labelling pod precedes the Task 7 hand-label kappa gate (S-06)

Deviation-log entry for `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` (Task 7 before
Task 8) and amendment item 2 ("kappa ≥ 0.70 before any GPU run"). Rule: "GPU run" in item 2 means
the measurement campaign; the labelling pod (Task 8) may run before the 300-prompt hand-label
kappa. If kappa < 0.70, the GPU labels are discarded in full, the instruction is amended under its
own record, and labelling is redone (one more pod session, about 1–2 GPU hours). Why: labels are
cheap and reproducible (frozen instruction, greedy decoding, batch identity); the hand labels are
the researcher's time and need not block a 1–2 h pod.

## 4. Zero non-EMPTY families at the 4096 mark (S-08)

Clarifies D1 of `2026-11-11-paper1-4096-mark-and-mix1-base.md` (fewer than three families → the
mark is served with the non-EMPTY families, H1 rejected at 4096). Rule: with zero non-EMPTY
families at 4096 under option A, the 4096 mark is dropped from every NATURAL_EOS and MIX cell
(E1 P05, E2 Q05/Q06, E5 S02 and the MIX1 4096 mark become no-op cells reported as EMPTY), H1 is
reported as rejected at 4096, and option B (long-context source, item 11) is the only way to serve
the mark. With one or two families, D1 applies as written and the family composition of P05, Q05,
Q06 and S02 is reported beside their results. Why: the code (`slice_p1a.mix1_weights`,
`_select_natural_eos_v2`) raises for zero families; the rule turns the exception into a reported
outcome without a post-hoc choice.

## 5. "Rebalance" at marks other than 4096 means drop-and-report (S-09)

Clarifies plan F1 ("the slice is rebalanced (shares, bins) before any GPU run") against B2 (split
shares never change after a slice is used) and D1 (no rescue at 4096). Rule: at every mark, an
EMPTY family is dropped from that mark and reported; shares, bins and seeds never change; H1 is
reported per mark. A redraw of the slice (p1a-v2) needs its own record. Why: the only
"rebalance" compatible with B2 and the pre-registered bins is the one D1 already prescribes.

## 6. The frozen labeller config's `runtime` block is superseded, not edited (S-11)

The CUDA amendment says it amends the `runtime` block of `labeller-config-v1.json`; the file is
frozen (SHA `1b7a7a3d…`) and still says Mac / mlx-lm / batch 1. Rule: the file stays as frozen;
the labels manifest `extra` and the paper's threats paragraph state that the runtime block is
superseded by the CUDA amendment (vLLM 0.25.0, bf16, batch 256, recorded per run in `engine`).

## 7. Stop rule §1.7 is enforced by `compare` (S-12)

`run_labelling compare` now lists the disagreeing slice-side units (`disagreements`) and takes
`--min-agree 19` (smoke) / `--min-agreement 0.95` (full run), exiting 1 with a STOP line when the
floor is not met (commit on `feature/paper1-slice-tooling`; the runbook rev 2 uses both). The
amendment's wording "counts and slice-side ids only" is thereby met; vault checkpoints are still
refused by `compare`.

## 8. Confirmation: vault prompt text may be sent to the rented GPU as labeller input only (S-02)

CUDA amendment §1.3 reads: vault prompt text is uploaded to the pod solely as labeller input,
the pod's copy of the pool is deleted before the pod is terminated (runbook §5), and no vault
text, raw model answer or per-prompt vault statistic is written to any output. The amendment was
signed by delegation (PR #7, merged by the researcher at b8e91bb) and says the researcher's own
signature covers that sentence. The researcher confirms §1.3 here in their own words, or the
vault partitions are left out of tomorrow's run (P1A and OPEN only; MIX1 then stays preliminary
until a later vault pass).

**Confirmed by the researcher in chat on 2026-11-12 ("Xác nhận mục 8"): CUDA amendment §1.3 as
written. All five partitions are labelled on the pod; the pool copy is deleted before termination;
no vault text, raw answer or per-prompt vault statistic is written to any output.**

## 9. Confirmation: equal family weights in binned NATURAL_EOS cells (S-07)

Task 12 spec §5 item 1 and ruling R5: every binned NATURAL_EOS cell (E1, E2 Q01–Q06, E5 S01–S04)
draws its prompts with equal weights over the non-EMPTY families of its bin; MIX1 weights are used
only by the MIX1 cells. The spec marks this "stand as approved" without a signature; the
researcher confirms it here (it fixes the family composition of the length-model TRAIN data).

## 10. Confirmation: MIX1 shares over five partitions, vault labels file bound (S-04)

`slice_pack run` requires `--labels-vault labels-vault.json` (ruling S4): shares and counts over
P1A, OPEN, VAULT-B, VAULT-P2, VAULT-P3 from the union of both labels files, vault labels used for
counts only; the vault labels file SHA-256 is bound in the slice manifest `extra`
(`mix1_labels_vault_sha256`) because `mix1-weights.json` binds exactly the slice-side labels file
and the slice manifest. The researcher confirms this binding place, and that the pooled F1–F5 counts of the
three vaults together (derivable by subtraction of the slice-side counts from `family_counts_pool`)
may be published; per-vault counts are not written anywhere.

## 11. Resolved: Q2 (no long-context source) is kept; D2 option B is void (S-01)

**Decided by the researcher in chat on 2026-11-13 ("Ký tất cả", on the recommendation below):
Q2 of `2026-11-10-paper1-workload-pool-open-questions.md` stands. Option B of D2 in
`2026-11-11-paper1-4096-mark-and-mix1-base.md` (a long-context source for F1/F2 at 4096) is void
for pool-v1; D1 (option A) and D3 are unchanged. No long-context dataset is downloaded, pool-v1
is not re-sealed, and no second labelling pass is planned. The text below is the recommendation
as it stood before the decision.**

Unchanged recommendation: keep Q2 (option A only); drop option B unless the labels show zero or one
family at 4096 (item 4). The decision is the researcher's and is not needed for the labelling pod;
it is needed before the slice is packed if option B is kept (its units would need a second
labelling pass).

## Supervisor (S-10)

The three post-seal facts (41.2 % of the pool excluded under B2, concentrated in the 1024 bin; 4096
TRAIN 258 / SELECTION 283 / FINAL 292 kept prompts) are still to be reported to the supervisor;
the date goes into amendment §4 when done.

## Sign-off

- Researcher: item 8 confirmed 2026-11-12 in chat. Items 1–7, 9, 10: signed "as written" in chat
  on 2026-11-13, words used: "Ký tất cả". Item 11: keep Q2, same date and words.

### Note recorded with the signature (2026-11-13; from reading code, nothing was run)

Stated to the researcher before signing, and accepted with it:

- Item 4's zero-family case at 4096 is not remote. The 4096 bin keeps 258 TRAIN / 283 SELECTION /
  292 FINAL prompts; a cell needs 64 per family and split, so an even spread over five families
  (about 52 in TRAIN) leaves every family EMPTY. Which case holds is unknown until labels exist.
- With item 11 resolved as "keep Q2", item 4's fallback to option B no longer exists: in the
  zero-family case the 4096 mark is dropped and H1 is reported as rejected there.
- A three-mark MIX1 is not supported by the calibration check as read on `main` 7414c8c:
  `src/paper1/nvidia_calibration.py:1300-1351` requires the uniform four-mark MIX1 composition.
  Whether the v3 path relaxes this was not checked. If it does not, the zero-family case stops
  the campaign at calibration (fail closed) and needs a change to pinned source under its own
  record before any GPU run. This is to be checked when the labels exist, before `slice_pack run`.
- Item 9 relies on the length model conditioning on the task class
  (`analysis/main/length_model.py:127-149`). That the v3 task class equals the F1–F5 label was
  not checked.
